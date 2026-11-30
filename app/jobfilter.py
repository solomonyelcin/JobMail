"""Decides whether a stored email is really about one of *your* job applications.

The classifier is deliberately broad; this second pass removes look-alikes (newsletters, course ads, bank and
shopping mail, tax "assessment" notices, job-alert digests) so they do not become rows in the applications sheet.
"""
import re

from .classify import MARKETING, STATUS_BY_CATEGORY, parse_sender

NON_JOB_DOMAINS = (
    "amazon", "flipkart", "swiggy", "zomato", "paytm", "phonepe", "gpay", "hdfcbank", "icicibank", "sbi", "axisbank",
    "kotak", "yesbank", "idfcfirstbank", "indusind", "bajajfinserv", "cred", "uber", "olacabs", "makemytrip", "irctc",
    "netflix", "spotify", "facebook", "facebookmail", "instagram", "twitter", "youtube", "quora", "medium", "substack",
    "coursera", "udemy", "simplilearn", "upgrad", "scaler", "geeksforgeeks", "leetcode", "educative", "pluralsight",
    "github", "stackoverflow", "airtel", "jio", "myntra", "nykaa", "bigbasket", "meesho", "ajio",
)
NON_JOB_SENDER = re.compile(
    r"newsletters?|marketing|promo(?:tion)?s?|offers?@|deals?|digest|statement|billing|invoice|receipt|orders?@|"
    r"job-?alerts?|jobs?-?listings?|recommendations?|suggest|bulk|campaign|weekly|daily@|noreply.*(?:shop|store)",
    re.I,
)
NON_JOB_SUBJECT = re.compile(
    r"\botp\b|one[- ]time password|verification code|invoice|receipt|your order|order (?:#|no\b|confirm)|shipped|"
    r"delivered|statement|e-?bill|\bpayment|refund|cashback|% off|\bsale\b|webinar|newsletter|subscription|"
    r"password|security alert|sign-?in|income tax|assessment year|risk assessment|self[- ]assessment|"
    r"performance (?:review|assessment)|\bpolicy\b|insurance|\bemi\b|top \d+ jobs|\d+ new jobs?|jobs? (?:for you|alert)|"
    r"recommended jobs|jobs you may|people also viewed|who viewed|profile views?",
    re.I,
)
JOB_CONTEXT = re.compile(
    r"application|applied|applying|candidate|candidature|position|\brole\b|vacanc|resume|\bcv\b|hiring|recruit|"
    r"interview|\bjob\b|opportunit|shortlist|your profile|career|joining|\bctc\b|salary|notice period", re.I)
NEEDS = {  # the category's own wording must also appear alongside real hiring context
    "rejected": re.compile(r"application|applied|applying|candidate|candidature|interview|position|\brole\b|resume|profile", re.I),
    "offer": re.compile(r"offer letter|job offer|employment|joining|position|\brole\b|\bctc\b|salary|compensation|designation", re.I),
    "assessment": re.compile(r"candidate|application|hiring|\brole\b|position|coding|hackerrank|codility|test link|shortlist|interview|round", re.I),
    "interview": re.compile(r"interview|candidate|application|position|\brole\b|recruit|hiring|resume|shortlist|screening", re.I),
}
BAD_COMPANY = {"your", "update", "updates", "notification", "notifications", "team", "dear", "hello", "hi", "re", "fwd",
               "important", "reminder", "action required", "welcome", "thank you", "thanks", "congratulations", "new",
               "no reply", "noreply", "support", "info", "admin", "service", "services", "mail", "email", "account"}


def sane_company(name):
    n = (name or "").strip()
    return 2 <= len(n) <= 40 and bool(re.search(r"[A-Za-z]", n)) and n.lower() not in BAD_COMPANY and not n[0].isdigit()


def is_job_mail(category, subject, sender, snippet="", body=""):
    """True when this email (already given a status-type category) is genuinely about a job application."""
    if category not in STATUS_BY_CATEGORY:
        return False
    subject = subject or ""
    _, addr = parse_sender(sender)
    local, _, domain = addr.partition("@")
    labels = set(domain.split("."))
    if labels & set(NON_JOB_DOMAINS) or NON_JOB_SENDER.search(local) or NON_JOB_SUBJECT.search(subject) or MARKETING.search(subject):
        return False
    text = f"{subject}\n{snippet or ''}\n{(body or '')[:1500]}"
    if not JOB_CONTEXT.search(text):
        return False
    need = NEEDS.get(category)
    return bool(need.search(text)) if need else True
