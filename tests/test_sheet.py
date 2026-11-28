import io
from datetime import datetime, timedelta, timezone

from openpyxl import load_workbook

from app.sync import now_iso

JD = ("We are hiring a Senior .NET Developer. Location: Chennai. Hybrid role. 8+ years experience required in C#, "
      "ASP.NET Core, Azure and SQL Server. Send your resume to careers@acme.com. Salary: 30 LPA. " * 2)


def ts(days_ago):
    return (datetime.now(timezone.utc) - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")


def seed(app):
    c = app.extensions["jobmail_db"].connect()
    for name, status, days in (("Acme", "interview", 20), ("Globex", "applied", 60), ("OldCo", "rejected", 300)):
        cur = c.execute("INSERT INTO applications (company, company_key, role, role_key, status, first_seen_at, last_activity_at)"
                        " VALUES (?,?,?,?,?,?,?) RETURNING id", (name, name.lower(), "Dev", "dev", status, ts(days), ts(days - 5 if days > 5 else 0)))
        aid = cur.fetchone()["id"]
        rows = [("opening", JD if name == "Acme" else "short", days + 3), ("applied", "Thanks for applying", days)]
        for cat, body, d in rows:
            c.execute("INSERT INTO emails (gmail_id, subject, sender, sender_email, body_text, received_at, category, company, role, application_id)"
                      " VALUES (?,?,?,?,?,?,?,?,?,?)", (f"{name}{cat}", f"{cat} {name}", f"{name} HR <hr@{name.lower()}.com>", f"hr@{name.lower()}.com", body, ts(d), cat, name, "Dev", aid))
    c.commit()
    c.close()


def test_sheet_rows_window_filters_and_details(app, auth_client):
    seed(app)
    items = auth_client.get("/api/sheet").get_json()["items"]
    assert {r["company"] for r in items} == {"Acme", "Globex"}  # OldCo is older than 6 months
    acme = next(r for r in items if r["company"] == "Acme")
    assert acme["applied_on"] == ts(20)[:10] and acme["date_basis"] == "Application confirmation"
    assert "Senior .NET Developer" in acme["jd"] and acme["location"].startswith("Chennai")
    assert "hybrid" in acme["work_mode"] and acme["contact"] == "careers@acme.com"
    globex = next(r for r in items if r["company"] == "Globex")
    assert globex["jd"] == ""  # the openings mail was too short to be a description
    assert len(auth_client.get("/api/sheet?days=730").get_json()["items"]) == 3
    assert [r["company"] for r in auth_client.get("/api/sheet?status=interview").get_json()["items"]] == ["Acme"]
    assert [r["company"] for r in auth_client.get("/api/sheet?q=azure").get_json()["items"]] == ["Acme"]
    assert [r["company"] for r in auth_client.get("/api/sheet?jd=1").get_json()["items"]] == ["Acme"]
    assert [r["company"] for r in auth_client.get(f"/api/sheet?from={ts(30)[:10]}").get_json()["items"]] == ["Acme"]


def test_sheet_xlsx_download(app, auth_client):
    seed(app)
    auth_client.post("/api/applications", json={"company": "=HYPERLINK(\"http://x\")", "role": "Dev", "status": "saved"})
    r = auth_client.get("/api/sheet.xlsx?status=interview")
    assert r.mimetype.endswith("spreadsheetml.sheet") and "attachment" in r.headers["Content-Disposition"]
    ws = load_workbook(io.BytesIO(r.data))["Applications"]
    assert [c.value for c in ws[1]][:6] == ["S no", "Company name", "Designation", "Job description", "Applied on", "Status"]
    assert ws.max_row == 2 and ws["B2"].value == "Acme" and ws["A2"].value == 1 and ws["F2"].value == "interview"
    assert ws["E2"].value.date().isoformat() == ts(20)[:10]
    assert ws.auto_filter.ref
    allrows = load_workbook(io.BytesIO(auth_client.get("/api/sheet.xlsx").data))["Applications"]
    formula = [c for row in allrows.iter_rows(min_row=2) for c in row if isinstance(c.value, str) and c.value.startswith("=")]
    assert formula and all(c.data_type == "s" for c in formula)  # text, never a live formula


def test_sheet_requires_login(client):
    assert client.get("/api/sheet").status_code == 401
    assert client.get("/api/sheet.xlsx").status_code == 401


def test_window_change_triggers_one_full_rescan(app, auth_client):
    from helpers import sync_all
    sync_all(auth_client)
    c = app.extensions["jobmail_db"].connect()
    c.execute("UPDATE meta SET value='90' WHERE key='synced_days'")
    c.commit()
    r = auth_client.post("/api/sync", json={}).get_json()
    while r["remaining"]:
        r = auth_client.post("/api/sync", json={}).get_json()
    assert c.one("SELECT value FROM meta WHERE key='synced_days'")["value"] == str(app.config["SYNC_DAYS"])
    c.close()
