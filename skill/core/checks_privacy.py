"""Privacy checks under N.D.R.Ct. 3.4 for district-court filings.

Rule 3.4(b)(1) requires redaction to the last four digits of a
social-security or taxpayer-identification number, the year of birth, a
minor's initials, and the last four digits of a financial-account number.
Rule 3.4(d)(1) requires a confidential information form with any filing that
contains redacted information. (Appendix K(c)(9) still cites "3.4(f)" for the
form; the March 2025 reorganization moved it to (d), and (f) is now
sanctions.)

Levels. Rule 3.1(g) says court personnel have no duty to review filings for
Rule 3.4 compliance, so an unredacted number is not a clerk's rejection
ground: it ranks RULE. It is still the filer's sole responsibility
(3.4(b)(2)), and the court may strike the document or sanction (3.4(f)).

Minors' names (3.4(b)(1)(C)) are not checked here: telling a minor's name
from an adult's takes reading, so the skill evaluates it in the session
with the other content checks.

Every finding is masked in its message. A report that quoted the full
number would put it back in front of whoever reads the report.
"""

from __future__ import annotations

import re
from pathlib import Path

from core.court_classifier import CaseType, FilingIdentity, identify_filing
from core.filing_models import FilingCheck, Level, Status

try:
    import fitz
except ImportError:  # pragma: no cover - environment-dependent
    fitz = None

_SSN = re.compile(r"(?<![\d-])(\d{3})-(\d{2})-(\d{4})(?![\d-])")
_SSN_BARE = re.compile(r"(?i)(?:social\s+security|ssn|s\.s\.n\.)[^\d\n]{0,30}"
                       r"(?<!\d)(\d{9})(?!\d)")
_EIN = re.compile(r"(?i)(?:tax(?:payer)?\s*(?:id|identification)|ein|tin)"
                  r"[^\d\n]{0,30}(?<![\d-])(\d{2})-(\d{7})(?![\d-])")
_MONTHS = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|"
           r"july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|"
           r"dec(?:ember)?)\.?")
_FULL_DATE = (rf"(?:{_MONTHS}\s+\d{{1,2}},?\s+\d{{4}}|\d{{1,2}}/\d{{1,2}}/\d{{2,4}}"
              rf"|\d{{4}}-\d{{2}}-\d{{2}})")
_BIRTH = re.compile(rf"(?i)(?:\bborn\b|\bbirth\s*date\b|\bdate\s+of\s+birth\b|"
                    rf"\bd\.?o\.?b\.?\b)[^.\n]{{0,25}}?({_FULL_DATE})")
_ACCOUNT_KW = re.compile(r"(?i)\b(?:account|acct\.?|a/c|card|routing|iban|"
                         r"loan|ira|401\(?k\)?|brokerage|policy)\b")
_DIGIT_RUN = re.compile(r"(?<![\d-])(\d(?:[ -]?\d){7,18})(?![\d-])")
_REDACTION_MARK = re.compile(r"(?i)\b(?:x{3}-x{2}-\d{4}|\*{3}-\*{2}-\d{4}|"
                             r"\[redacted\]|redacted|xxxx\d{4})\b|\b[x*]{4,}\d{4}\b")


def _mask(digits: str) -> str:
    d = re.sub(r"\D", "", digits)
    return "•" * max(len(d) - 4, 0) + d[-4:]


def _luhn(d: str) -> bool:
    total, alt = 0, False
    for ch in reversed(d):
        n = int(ch)
        if alt:
            n *= 2
            if n > 9:
                n -= 9
        total += n
        alt = not alt
    return total % 10 == 0


def find_ssn_tin(text: str) -> list[str]:
    out = [f"SSN ending {m.group(3)}" for m in _SSN.finditer(text)]
    out += [f"SSN ending {m.group(1)[-4:]}" for m in _SSN_BARE.finditer(text)]
    out += [f"TIN ending {m.group(2)[-4:]}" for m in _EIN.finditer(text)]
    return out


def find_birth_dates(text: str) -> list[str]:
    return [m.group(1) for m in _BIRTH.finditer(text)]


def find_account_numbers(text: str) -> list[str]:
    """Digit runs of 8-19 that look like account numbers: a financial word
    within 60 characters before, or a 13-19 digit run that passes Luhn
    (card numbers). Case numbers, phone numbers, ZIP codes, and SSNs have
    their own shapes and are excluded by the length and hyphen rules."""
    found = []
    for m in _DIGIT_RUN.finditer(text):
        raw = m.group(1)
        d = re.sub(r"\D", "", raw)
        if not 8 <= len(d) <= 19:
            continue
        if _SSN.fullmatch(raw) or re.fullmatch(r"\d{3}[ -]\d{3}[ -]\d{4}", raw):
            continue
        before = text[max(0, m.start() - 60):m.start()]
        if _ACCOUNT_KW.search(before) or (13 <= len(d) <= 19 and _luhn(d)):
            found.append(_mask(d))
    return found


def run_privacy_checks(pdf_path: str | Path,
                       ident: FilingIdentity | None = None) -> list[FilingCheck]:
    if fitz is None:
        return [FilingCheck("DP-001", "No full SSN or TIN", "N.D.R.Ct. 3.4(b)(1)(A)",
                            Status.UNDETERMINED, message="PyMuPDF is not "
                            "installed; privacy was not checked.")]
    doc = fitz.open(str(pdf_path))
    if doc.needs_pass:
        return []
    pages = [p.get_text() for p in doc]
    redaction_bars = any(_redaction_bars(p) for p in doc)
    doc.close()
    ident = ident or identify_filing(pages[0] if pages else "")

    def per_page(finder):
        hits = []
        for i, t in enumerate(pages, 1):
            hits += [(i, h) for h in finder(t)]
        return hits

    checks = []

    ssn = per_page(find_ssn_tin)
    c = FilingCheck("DP-001", "No full Social Security or taxpayer ID number",
                    "N.D.R.Ct. 3.4(b)(1)(A)", Status.PASS,
                    message="No full SSN or TIN found.")
    if ssn:
        c.status, c.level = Status.FAIL, Level.RULE
        c.pages = sorted({p for p, _ in ssn})
        c.message = (f"Full number(s) on page(s) {_pl(c.pages)}: "
                     + ", ".join(sorted({h for _, h in ssn}))
                     + ". Redact to the last four digits and list the full "
                     "number on a confidential information form. Clerks do "
                     "not screen for this (3.1(g)); the court may strike the "
                     "document or impose sanctions (3.4(f)).")
    checks.append(c)

    dob = per_page(find_birth_dates)
    c = FilingCheck("DP-002", "No full birth date", "N.D.R.Ct. 3.4(b)(1)(B)",
                    Status.PASS, message="No full birth date found.")
    if dob:
        c.status = Status.FAIL
        c.pages = sorted({p for p, _ in dob})
        if ident.case_type is CaseType.CRIMINAL:
            c.level = Level.INFO
            c.message = (f"Full birth date(s) on page(s) {_pl(c.pages)}. A "
                         "defendant's birth date is exempt in criminal "
                         "filings (3.4(b)(3)(F)); anyone else's must be "
                         "reduced to the year.")
        else:
            c.level = Level.RULE
            c.message = (f"Full birth date(s) on page(s) {_pl(c.pages)}. "
                         "Reduce to the year of birth (3.4(b)(1)(B)).")
    checks.append(c)

    acct = per_page(find_account_numbers)
    c = FilingCheck("DP-003", "No full financial-account number",
                    "N.D.R.Ct. 3.4(b)(1)(D)", Status.PASS,
                    message="No full account number found.")
    if acct:
        c.status, c.level = Status.FAIL, Level.RULE
        c.pages = sorted({p for p, _ in acct})
        c.message = (f"Possible account number(s) on page(s) {_pl(c.pages)}: "
                     + ", ".join(sorted({h for _, h in acct}))
                     + ". Redact to the last four digits.")
    checks.append(c)

    redacted = any(_REDACTION_MARK.search(t) for t in pages) or redaction_bars \
        or re.search(r"(?i)\b(?:ends?|ending)\s+in\s+\d{4}\b", "\n".join(pages))
    c = FilingCheck("DP-004", "Confidential information form",
                    "N.D.R.Ct. 3.4(d)(1); App. K(c)(9)", Status.PASS,
                    message="No redactions found; no form needed.")
    if redacted:
        c.status, c.level = Status.FAIL, Level.INFO
        c.message = ("The document appears to contain redactions. File a "
                     "confidential information form (Appendix H) with it, "
                     "listing each redacted item; Appendix K(c)(9) makes a "
                     "redacted filing without one a rejection ground.")
    checks.append(c)

    return checks


def _redaction_bars(page) -> bool:
    """Solid black boxes about one text line tall: the usual redaction mark.
    Also a Redact annotation not yet applied."""
    for d in page.get_drawings():
        f = d.get("fill")
        r = d["rect"]
        if f and all(v < 0.1 for v in f[:3]) and 6 <= r.height <= 24 \
                and r.width >= 20:
            return True
    for a in page.annots() or []:
        if a.type[1] == "Redact":
            return True
    return False


def _pl(pages):
    return ", ".join(map(str, pages))
