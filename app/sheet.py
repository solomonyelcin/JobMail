"""The job applications sheet: one row per application with the details pulled from its emails.
Used by the in-app grid (/api/sheet) and the Excel download (/api/sheet.xlsx)."""
import io
import re
from datetime import datetime, timedelta, timezone

from . import jobinfo
from .classify import STATUS_BY_CATEGORY
from .jobfilter import is_job_mail, sane_company

DEFAULT_DAYS = 183  # about 6 months
JD_CATEGORIES = ("opening", "recruiter", "applied", "assessment", "interview", "offer")
JD_MIN, JD_MAX = 200, 1500
COLUMNS = [  # (key, heading, width)
    ("sno", "S no", 6), ("company", "Company name", 26), ("role", "Designation", 28),
    ("jd", "Job description", 60), ("applied_on", "Applied on", 13), ("status", "Status", 13),
    ("date_basis", "Date based on", 20), ("location", "Location", 18), ("work_mode", "Work mode", 12),
    ("experience", "Experience asked", 16), ("pay", "Salary / CTC mentioned", 20), ("source", "Source (sender)", 24),
    ("contact", "Contact / apply email", 28), ("link", "Job link", 30), ("next_date", "Next date", 13),
    ("last_activity", "Last update", 13), ("days_quiet", "Days since update", 10), ("latest", "Latest email", 40),
    ("emails", "Emails", 8), ("fit", "Fit score", 9), ("notes", "Your notes", 30),
]


def _day(iso):
    return (iso or "")[:10]


def _clean(text):
    return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n", (text or "").replace("\r", ""))).strip()


def _pick_jd(emails):
    """The longest message that reads like a job post or confirmation, preferring openings and recruiter mail."""
    for cats in (("opening", "recruiter"), ("applied", "assessment", "interview", "offer")):
        best = max((e for e in emails if e["category"] in cats), key=lambda e: len(e["body_text"] or ""), default=None)
        if best and len(best["body_text"] or "") >= JD_MIN:
            t = _clean(best["body_text"])
            return (t[:JD_MAX].rsplit(" ", 1)[0] + " …") if len(t) > JD_MAX else t
    return ""


def build_rows(conn, days=DEFAULT_DAYS, now=None):
    now = now or datetime.now(timezone.utc).replace(tzinfo=None)
    cutoff = (now - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    apps = conn.all("SELECT id, company, role, status, status_locked, notes, source, first_seen_at, last_activity_at FROM applications"
                    " WHERE last_activity_at >= ? ORDER BY last_activity_at DESC", (cutoff,))
    by_app = {}
    for e in conn.all("SELECT application_id, subject, sender, sender_email, snippet, body_text, received_at, category, fit_score"
                      " FROM emails WHERE application_id IS NOT NULL ORDER BY received_at"):
        if is_job_mail(e["category"], e["subject"], e["sender"], e["snippet"], e["body_text"]):  # drop look-alikes
            by_app.setdefault(e["application_id"], []).append(e)
    rows = []
    for a in apps:
        emails = by_app.get(a["id"], [])
        if a["source"] != "manual" and (not emails or not sane_company(a["company"])):
            continue  # only newsletters, alerts or other non-application mail: not a real application
        if emails and a["source"] != "manual" and not a["status_locked"]:
            a = dict(a, status=STATUS_BY_CATEGORY[emails[-1]["category"]])  # status from genuine mail only
        applied = [e for e in emails if e["category"] == "applied"]
        if applied:
            on, basis = _day(applied[0]["received_at"]), "Application confirmation"
        elif a["source"] == "manual" or not emails:
            on, basis = _day(a["first_seen_at"]), "Added by you"
        else:
            on, basis = _day(emails[0]["received_at"]), "First email received"
        info = {}
        for e in reversed(emails):  # newest first: take the first value found for each detail
            for k, v in jobinfo.extract({"subject": e["subject"], "body_text": e["body_text"], "sender_email": e["sender_email"]}, now).items():
                if v and not info.get(k):
                    info[k] = v
        nxt = next((d["date"] for d in sorted(info.get("dates", []), key=lambda d: d["date"]) if d["date"] >= now.date().isoformat()), "")
        latest = emails[-1] if emails else None
        scores = [e["fit_score"] for e in emails if e["fit_score"] is not None]
        quiet = (now.date() - datetime.strptime(_day(a["last_activity_at"]), "%Y-%m-%d").date()).days
        rows.append({
            "id": a["id"], "company": a["company"], "role": a["role"], "jd": _pick_jd(emails), "applied_on": on,
            "status": a["status"], "date_basis": basis, "location": info.get("location", ""),
            "work_mode": ", ".join(info.get("work_mode", [])), "experience": info.get("experience", ""),
            "pay": info.get("pay", ""), "source": re.sub(r"\s*<.*", "", latest["sender"]).strip('" ') if latest else "",
            "contact": (info.get("apply_to") or [""])[0], "link": (info.get("links") or [""])[0], "next_date": nxt,
            "last_activity": _day(a["last_activity_at"]), "days_quiet": quiet,
            "latest": latest["subject"] if latest else "", "emails": len(emails),
            "fit": max(scores) if scores else None, "notes": a["notes"],
        })
    return rows


def filter_rows(rows, q="", status="", start="", end="", mode="", jd_only=False):
    out = []
    terms = q.lower().split()
    for r in rows:
        hay = " ".join(str(r[k]) for k in ("company", "role", "jd", "location", "source", "latest", "notes")).lower()
        if any(t not in hay for t in terms):
            continue
        if status and r["status"] != status:
            continue
        if start and r["applied_on"] < start:
            continue
        if end and r["applied_on"] > end:
            continue
        if mode and mode.lower() not in r["work_mode"].lower():
            continue
        if jd_only and not r["jd"]:
            continue
        out.append(r)
    return out


def to_xlsx(rows):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter
    wb = Workbook()
    ws = wb.active
    ws.title = "Applications"
    head_fill = PatternFill("solid", fgColor="1F4E79")
    for c, (_, title, width) in enumerate(COLUMNS, 1):
        cell = ws.cell(1, c, title)
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), head_fill
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = width
    date_cols = {"applied_on", "next_date", "last_activity"}
    for n, r in enumerate(rows, 1):
        r = dict(r, sno=n)
        for c, (key, _, _) in enumerate(COLUMNS, 1):
            v = r.get(key)
            if key in date_cols and v:
                v = datetime.strptime(v, "%Y-%m-%d")
            cell = ws.cell(n + 1, c, v)
            if isinstance(v, str):
                cell.data_type = "s"  # never let email text turn into a formula
            if key in date_cols:
                cell.number_format = "dd-mmm-yyyy"
            cell.alignment = Alignment(vertical="top", wrap_text=key in ("jd", "latest", "notes", "contact"))
            if key == "link" and v.startswith("http"):
                cell.hyperlink, cell.font = v, Font(color="0563C1", underline="single")
        if r.get("jd"):
            ws.row_dimensions[n + 1].height = 75
    ws.freeze_panes = "D2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLUMNS))}{max(len(rows), 1) + 1}"
    ws.row_dimensions[1].height = 30
    s = wb.create_sheet("Summary")
    s.append(["Status", "Applications"])
    for c in s[1]:
        c.font = Font(bold=True)
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    for st in ("saved", "applied", "assessment", "interview", "offer", "rejected", "withdrawn"):
        s.append([st.capitalize(), counts.get(st, 0)])
    s.append(["Total", len(rows)])
    s["A" + str(s.max_row)].font = s["B" + str(s.max_row)].font = Font(bold=True)
    s.column_dimensions["A"].width = 18
    s.append([])
    s.append(["Generated", datetime.now(timezone.utc).strftime("%d-%b-%Y %H:%M UTC")])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
