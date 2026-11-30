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
        rows = [("applied", JD if name == "Acme" else "Thanks for applying", days), ("interview" if name == "Acme" else "applied", "Interview scheduled for your application", max(days - 2, 0))]
        for cat, body, d in rows:
            c.execute("INSERT INTO emails (gmail_id, subject, sender, sender_email, body_text, received_at, category, company, role, application_id)"
                      " VALUES (?,?,?,?,?,?,?,?,?,?)", (f"{name}{cat}{d}", f"{cat} {name}", f"{name} HR <hr@{name.lower()}.com>", f"hr@{name.lower()}.com", body, ts(d), cat, name, "Dev", aid))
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
    for _ in range(12):  # bounded: a restarting rescan would never reach remaining == 0
        if not r["remaining"]:
            break
        r = auth_client.post("/api/sync", json={}).get_json()
    assert r["remaining"] == 0
    assert c.one("SELECT value FROM meta WHERE key='synced_days'")["value"] == str(app.config["SYNC_DAYS"])
    c.close()


def test_look_alikes_are_not_applications():
    from app.jobfilter import is_job_mail, sane_company
    ok = is_job_mail("applied", "Thank you for applying to Acme", "Acme Careers <jobs@acme.com>", "We received your application")
    assert ok
    assert is_job_mail("interview", "Interview invitation - Backend Engineer", "HR <hr@globex.io>", "Please share your availability for the interview")
    # bank, shopping, tax, course and alert-digest mail that the broad classifier can mis-tag
    assert not is_job_mail("rejected", "Unfortunately your payment failed", "HDFC <alerts@hdfcbank.net>", "other candidates")
    assert not is_job_mail("assessment", "Income tax assessment year 2026-27", "IT Dept <info@incometax.gov.in>", "candidate")
    assert not is_job_mail("interview", "Crack the coding interview: 50% off", "Learn <hello@scaler.com>", "interview")
    assert not is_job_mail("applied", "Your application to our course", "News <newsletter@acme.com>", "thanks for your interest")
    assert not is_job_mail("rejected", "Unfortunately your order was cancelled", "Shop <care@amazon.in>", "your order")
    assert not is_job_mail("rejected", "Unfortunately the match was cancelled", "Club <hello@club.com>", "weekend game")  # no hiring context
    assert not is_job_mail("opening", "10 new jobs for you", "LinkedIn <jobalerts@linkedin.com>", "")
    assert not sane_company("Your") and not sane_company("") and sane_company("Acme Corp")


def test_sheet_hides_non_applications_and_uses_genuine_status(app, auth_client):
    seed(app)
    c = app.extensions["jobmail_db"].connect()
    junk = c.execute("INSERT INTO applications (company, company_key, role, role_key, status, first_seen_at, last_activity_at)"
                     " VALUES ('Pizza','pizza','','','rejected',?,?) RETURNING id", (ts(3), ts(3))).fetchone()["id"]
    c.execute("INSERT INTO emails (gmail_id, subject, sender, sender_email, body_text, received_at, category, company, application_id)"
              " VALUES ('pz','Unfortunately we are out of pizza','Pizza <deals@pizza.com>','deals@pizza.com','sorry',?,'rejected','Pizza',?)", (ts(3), junk))
    acme = c.one("SELECT id FROM applications WHERE company='Acme'")["id"]
    c.execute("INSERT INTO emails (gmail_id, subject, sender, sender_email, body_text, received_at, category, company, application_id)"
              " VALUES ('ac2',?,'Acme <newsletter@acme.com>','newsletter@acme.com','sale',?,'rejected','Acme',?)",
              ("Unfortunately 50% off", ts(1), acme))
    c.commit()
    c.close()
    items = auth_client.get("/api/sheet").get_json()["items"]
    assert {r["company"] for r in items} == {"Acme", "Globex"}      # Pizza is gone
    assert next(r for r in items if r["company"] == "Acme")["status"] == "interview"  # the fake "rejected" did not flip it


def test_not_a_job_removes_and_ignores_emails(app, auth_client):
    seed(app)
    aid = auth_client.get("/api/sheet").get_json()["items"][0]["id"]
    assert auth_client.delete(f"/api/applications/{aid}?ignore=1").status_code == 200
    c = app.extensions["jobmail_db"].connect()
    assert c.one("SELECT COUNT(*) AS n FROM ignored_messages")["n"] == 2
    assert c.one("SELECT COUNT(*) AS n FROM emails WHERE application_id=?", (aid,))["n"] == 0
    c.close()
    assert aid not in [r["id"] for r in auth_client.get("/api/sheet").get_json()["items"]]


def test_first_sync_finishes_in_batches(app, auth_client):
    """A changed look-back window triggers ONE rescan; it must not restart on every batch."""
    n, r = 0, {"remaining": 1}
    while r["remaining"] and n < 12:
        r = auth_client.post("/api/sync", json={}).get_json()
        n += 1
    assert r["remaining"] == 0 and n < 12
    c = app.extensions["jobmail_db"].connect()
    assert c.one("SELECT value FROM meta WHERE key='synced_days'")["value"] == str(app.config["SYNC_DAYS"])
    c.close()
