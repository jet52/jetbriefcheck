"""HTML report for the district-court pre-filing check.

Written for the lawyer about to file: what will likely get the filing
rejected comes first, each item with the rule or Appendix K provision a clerk
would cite and the page to look at. Colors are the Okabe-Ito palette, which
stays distinguishable under red-green color blindness, and every item also
carries a text label, so color is never the only signal.
"""

from __future__ import annotations

import html
from datetime import datetime
from typing import Optional

from core.filing_models import FilingCheck, Level, Status, Verdict, verdict

# Things the portal asks for that no PDF can show (App. K(a), (b), (d)).
PORTAL_ONLY = [
    "the filing code (event code) matches the document (App. K(b)(1))",
    "the filing fee, if one is due, is paid with the filing code that includes "
    "it (App. K(a)(2))",
    "party names and addresses are entered in File & Serve's Parties section, "
    "without AKA/DBA in the name field and not in all capitals (App. K(a)(4), "
    "(a)(5), (a)(7))",
    "the case type is correct for an initiating document (App. K(a)(6))",
    "the service document's filing description says who was served "
    "(App. K(b)(2))",
    "each exhibit's filing description names what it is, e.g. “Exhibit "
    "A—Drug Laboratory Report” (App. K(d)(1))",
    "the document description matches the document, without unnecessary "
    "abbreviations (App. K(c)(6))",
]

_VERDICT = {
    Verdict.READY: ("Ready to file", "Nothing found that a clerk would likely "
                    "reject. Review the other items below before filing.",
                    "#009E73"),
    Verdict.FIX: ("Likely rejected — fix before filing", "", "#D55E00"),
    Verdict.CHECK: ("Check by hand before filing", "", "#0072B2"),
}
_SECTIONS = [
    ("fix", "Fix before filing", "Likely rejection grounds", "#D55E00", "FIX"),
    ("may", "May be rejected", "Fix to be safe", "#E69F00", "MAY"),
    ("rule", "Rule problems the court enforces",
     "The clerk will not reject for these, but the court may strike, "
     "sanction, or disregard", "#CC79A7", "RULE"),
    ("check", "Check by hand", "Could not be determined from the PDF",
     "#0072B2", "CHECK"),
    ("info", "Good to know", "Not rejection grounds", "#56B4E9", "INFO"),
]


def _esc(s) -> str:
    return html.escape(str(s or ""), quote=True)


def _bucket(c: FilingCheck) -> Optional[str]:
    if c.status is Status.UNDETERMINED:
        return "check"
    if c.status is Status.FAIL:
        return c.level.value
    return None


def build_filing_report(*, checks: list[FilingCheck], identity: dict,
                        pdf_name: str, hidden: Optional[dict] = None,
                        version: str = "", model_note: str = "") -> str:
    v = verdict(checks)
    title, sub, color = _VERDICT[v]
    buckets: dict[str, list[FilingCheck]] = {k: [] for k, *_ in _SECTIONS}
    passed = []
    for c in checks:
        b = _bucket(c)
        (buckets[b].append(c) if b else passed.append(c))
    if v is Verdict.READY and (buckets["may"] or buckets["rule"]):
        bits = []
        if buckets["may"]:
            n = len(buckets["may"])
            bits.append(f"{n} the clerk may reject")
        if buckets["rule"]:
            n = len(buckets["rule"])
            bits.append(f"{n} that break{'s' if n == 1 else ''} a rule the "
                        "court enforces")
        sub = ("Nothing a clerk would likely reject, but fix these before "
               "filing: " + " and ".join(bits) + ".")
    if v is Verdict.FIX:
        n = len(buckets["fix"])
        sub = f"{n} item{'s' if n != 1 else ''} the clerk would likely reject."
    elif v is Verdict.CHECK:
        n = len(buckets["check"])
        sub = (f"No likely rejection found, but {n} item{'s' if n != 1 else ''} "
               "could not be checked from the PDF.")

    ident = identity or {}
    meta = " · ".join(x for x in (
        ident.get("title"),
        f"{ident['county']} County" if ident.get("county") else None,
        f"Case No. {ident['case_number']}" if ident.get("case_number") else None,
        (ident.get("case_type") or "").replace("unknown", "") or None,
    ) if x)

    parts = [f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Filing Check: {_esc(pdf_name)}</title>
<style>{_CSS}</style></head><body><main>
<header><p class="kicker">North Dakota district court · pre-filing check</p>
<h1>{_esc(pdf_name)}</h1><p class="meta">{_esc(meta)}</p></header>
<p class="test-banner"><strong>Test tool.</strong> {_esc(TEST_TOOL_NOTICE)}</p>
<section class="verdict" style="border-color:{color}">
<p class="verdict-label" style="color:{color}">{_esc(title)}</p>
<p>{_esc(sub)}</p>{f'<p class="model-note">{_esc(model_note)}</p>' if model_note else ''}
</section>"""]

    parts.append(_hidden_section(hidden))

    for key, heading, gloss, col, label in _SECTIONS:
        items = buckets[key]
        if not items:
            continue
        parts.append(f'<section><h2><span class="tag" style="background:{col}">'
                     f'{label}</span> {_esc(heading)} <span class="count">'
                     f'{len(items)}</span></h2><p class="gloss">{_esc(gloss)}</p>'
                     '<ol class="items">')
        for c in items:
            pages = (f'<span class="pages">page{"s" if len(c.pages) != 1 else ""} '
                     f'{_esc(", ".join(map(str, c.pages)))}</span>'
                     if c.pages else "")
            parts.append(f'<li><p class="item-head"><strong>{_esc(c.name)}</strong>'
                         f' {pages}</p><p>{_esc(c.message)}</p>'
                         f'<p class="ref">{_esc(c.ref)} · {_esc(c.check_id)}</p>'
                         + (f'<p class="details">{_esc(c.details)}</p>'
                            if c.details else "") + '</li>')
        parts.append("</ol></section>")

    parts.append('<section><h2>Check in the e-filing portal</h2><p class="gloss">'
                 'Appendix K also requires these, which live in File &amp; Serve, '
                 'not in the PDF:</p><ul class="portal">'
                 + "".join(f"<li>{_esc(p)}</li>" for p in PORTAL_ONLY)
                 + "</ul></section>")

    parts.append(f'<details><summary>Passed ({len(passed)})</summary>'
                 '<ul class="passed">'
                 + "".join(f'<li><strong>{_esc(c.name)}</strong> — '
                           f'{_esc(c.message)} <span class="ref">{_esc(c.ref)}'
                           f'</span></li>' for c in passed)
                 + "</ul></details>")

    now = datetime.now()   # %-d is not portable to Windows
    stamp = f"{now:%B} {now.day}, {now:%Y}" + (f" · {_esc(version)}"
                                                if version else "")
    parts.append(f'<footer><p>Checked {stamp}. Advisory: '
                 'this report flags likely problems under N.D.R.Ct. 3.1, 3.4, '
                 '3.5 and Appendix K, and N.D.R.Civ.P. 56(c)(2). It does not '
                 'replace reading the rules, and the clerk and court decide.'
                 '</p></footer></main></body></html>')
    return "\n".join(parts)


def _hidden_section(hidden: Optional[dict]) -> str:
    """Concealed text, shown in full: this report is read by the person who
    filed the document, and they need to see what is in it."""
    from core.hidden_text import HiddenTextReview, normalize_for_display

    if not hidden:
        return ""
    review = HiddenTextReview.from_dict(hidden)
    if not review.scanned or not review.spans:
        return ('<p class="hidden-ok">' + _esc(review.coverage_line or
                "No concealed text found.") + "</p>")
    rows = "".join(
        f"<li><strong>{_esc(s.label)}</strong> \u2014 {_esc(s.where)}"
        + (f"<br><span class=\"ref\">{_esc(s.explanation)}</span>"
           if s.explanation else "")
        + f"<blockquote>{_esc(normalize_for_display(s.text, 600))}</blockquote></li>"
        for s in review.spans[:20])
    more = (f"<p>And {len(review.spans) - 20} more.</p>"
            if len(review.spans) > 20 else "")
    return ('<section class="hidden alert"><h2>Concealed text in this document'
            '</h2><p>Text a reader of the page cannot see, but that a machine '
            'reading the file will. It is not a rejection ground, but it travels '
            'with the filing: remove it unless you put it there on purpose.</p>'
            f'<ol>{rows}</ol>{more}</section>')


# Shown on every district report: the checker is offered for comparison with a
# person's own reading of the rules, not as a decision.
TEST_TOOL_NOTICE = ("This report is a supplemental evaluation to assist the "
                    "individual evaluation by the filer, lawyer, or clerk.")

_CSS = """
:root{--ink:#1d1d1f;--muted:#5b5b60;--line:#d9d9de;--bg:#ffffff;--card:#f6f6f8}
@media (prefers-color-scheme:dark){:root{--ink:#ececf0;--muted:#a3a3ab;
--line:#3a3a40;--bg:#151517;--card:#1f1f23}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:16px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif}
main{max-width:860px;margin:0 auto;padding:24px 16px 48px}
.kicker{color:var(--muted);font-size:13px;text-transform:uppercase;
letter-spacing:.06em;margin:0}h1{font-size:22px;margin:4px 0;word-break:break-word}
.meta{color:var(--muted);margin:0 0 16px}
.verdict{border:2px solid;border-radius:10px;padding:14px 16px;margin:16px 0;
background:var(--card)}.verdict p{margin:4px 0}
.verdict-label{font-size:20px;font-weight:700}
.model-note{font-size:14px;color:var(--muted)}
.test-banner{border:2px dashed var(--muted);border-radius:10px;padding:10px 14px;margin:12px 0;font-size:15px}
h2{font-size:17px;margin:28px 0 4px;display:flex;align-items:center;gap:8px;
flex-wrap:wrap}.count{color:var(--muted);font-weight:400}
.tag{color:#000;font-size:11px;font-weight:700;padding:2px 7px;border-radius:4px;
letter-spacing:.05em}.gloss{color:var(--muted);margin:0 0 8px;font-size:14px}
.items{padding-left:20px}.items li{margin:0 0 14px}.items p{margin:2px 0}
.item-head .pages{color:var(--muted);font-size:14px;margin-left:6px}
.ref{color:var(--muted);font-size:13px}.details{font-size:13px;color:var(--muted)}
.portal,.passed{padding-left:20px;font-size:14px}.portal li,.passed li{margin:4px 0}
details{margin-top:24px}summary{cursor:pointer;font-weight:600}
.hidden.alert{border:2px solid #D55E00;border-radius:10px;padding:8px 16px;
margin-top:16px;background:var(--card)}.hidden.alert h2{margin-top:8px}.hidden-ok{color:var(--muted);font-size:14px}
blockquote{margin:6px 0 0;padding:6px 10px;border-left:3px solid var(--line);
font-family:ui-monospace,Menlo,monospace;font-size:13px;white-space:pre-wrap;
word-break:break-word}
footer{margin-top:32px;color:var(--muted);font-size:13px;
border-top:1px solid var(--line);padding-top:12px}
"""
