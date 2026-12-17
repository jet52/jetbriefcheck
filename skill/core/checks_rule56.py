"""Summary-judgment brief limits, N.D.R.Civ.P. 56(c)(2).

The only typography rule for district-court filings: a principal or answer
brief may not exceed 38 pages and a reply 12, footnotes included; type must be
12 point or larger with no more than 16 characters per inch; text must be
double-spaced, except that quotations may be single-spaced and indented.

These rank RULE: the court enforces them, not the clerk, and 56(c)(2)(C)
lets the court enlarge the page limit on an application filed at least seven
days before the brief is due. A brief that is not on a Rule 56 motion has no
length or typography limit in the district-court rules; N.D.R.Ct. 3.1(i)'s
double spacing governs paper filings only.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter
from pathlib import Path

from core.checks_structure import (_BAR_ID, _CITY_ZIP, _EMAIL, _PHONE,
                                   _is_heading, _is_sig_start, _lines,
                                   point_size)
from core.court_classifier import BriefKind, DocType, FilingIdentity, identify_filing
from core.filing_models import FilingCheck, Level, Status

try:
    import fitz
except ImportError:  # pragma: no cover - environment-dependent
    fitz = None

PRINCIPAL_LIMIT = 38
REPLY_LIMIT = 12
MIN_POINT = 12.0
POINT_TOLERANCE = 0.05
MAX_CPI = 16.0
# Characters per inch is measured on lines that run most of the text width,
# so a short last line of a paragraph does not dilute the average.
FULL_LINE_FRACTION = 0.85
# Double spacing at 12 point is a 24-point baseline gap; anything under 1.5x
# the type size is single-spaced (1.15 "multiple" spacing included).
SINGLE_SPACED_RATIO = 1.5
INDENT_PT = 18


def run_rule56_checks(pdf_path: str | Path,
                      ident: FilingIdentity | None = None) -> list[FilingCheck]:
    if fitz is None:
        return []
    doc = fitz.open(str(pdf_path))
    if doc.needs_pass or doc.page_count == 0:
        return []
    ident = ident or identify_filing(doc[0].get_text())
    if not (ident.doc_type is DocType.BRIEF and ident.rule56):
        doc.close()
        return []
    checks = [_check_pages(doc, ident)]
    ocr = _ocr_share(doc)
    if ocr >= 0.5:
        for cid, name in (("DB-002", "Type 12 point or larger"),
                          ("DB-003", "No more than 16 characters per inch"),
                          ("DB-004", "Double-spaced (quotations excepted)")):
            checks.append(FilingCheck(
                cid, name, "N.D.R.Civ.P. 56(c)(2)(B)", Status.UNDETERMINED,
                message="The brief is a scan; type size, character density, "
                "and spacing cannot be measured from an OCR text layer. "
                "Check them against the printed page."))
        doc.close()
        return checks
    lines = _lines(doc)
    body = [ln for ln in _typography_lines(lines, ident) if not _is_heading(ln)]
    spans = _body_spans(doc)
    checks += [_check_type_size(spans), _check_cpi(body),
               _check_spacing(body, spans)]
    doc.close()
    return checks


def _typography_lines(lines, ident: FilingIdentity):
    """Lines to measure: after the title on page 1, before the final
    signature block, outside header and footer zones. Unlike the paragraph
    check's body, this does not stop at the first signature-like line (a
    "Dated" or "/s/" can appear early, in a quoted exhibit or a cover block);
    it stops at the last cluster, which is the filer's own signature."""
    start = 0
    words = ident.title.split()[-3:] if ident.title else []
    if words:
        tail = " ".join(words)
        for i, ln in enumerate(lines):
            if ln.page == 1 and ln.text.endswith(tail):
                start = i + 1
                break
    # A signature block closes the document. Signature-like lines in the
    # first half of a multi-page filing are something else: a pro se cover
    # carried "Dated ..." and "Respectfully Submitted" on page 1 of 31.
    pages = max((ln.page for ln in lines), default=1)
    sig = [i for i, ln in enumerate(lines) if i >= start and _is_sig_start(ln)
           and (pages <= 2 or ln.page > pages / 2)]
    end = len(lines)
    if sig:
        last_page = lines[sig[-1]].page
        end = next(i for i in sig if lines[i].page == last_page)
    return [ln for ln in lines[start:end]
            if ln.page_height * 0.06 < ln.y < ln.page_height * 0.90]


def _ocr_share(doc) -> float:
    from core.checks_rendering import _ocr_pages
    return len(_ocr_pages(doc)) / max(doc.page_count, 1)


def _check_pages(doc, ident: FilingIdentity) -> FilingCheck:
    kind = ident.brief_kind or BriefKind.PRINCIPAL
    limit = REPLY_LIMIT if kind is BriefKind.REPLY else PRINCIPAL_LIMIT
    c = FilingCheck("DB-001", "Rule 56 brief within the page limit",
                    "N.D.R.Civ.P. 56(c)(2)(A)", Status.PASS)
    n = doc.page_count
    label = {BriefKind.REPLY: "reply", BriefKind.ANSWER: "answer"}.get(kind,
                                                                      "principal")
    if n > limit:
        c.status, c.level = Status.FAIL, Level.RULE
        c.message = (f"This {label} brief is {n} pages; the limit is {limit}, "
                     "footnotes included. To exceed it, apply to the court "
                     "(two pages at most) at least seven days before the brief "
                     "is due (56(c)(2)(C)).")
    else:
        c.message = f"{n} pages; the {label}-brief limit is {limit}."
    return c


def _body_spans(doc) -> list[dict]:
    """Text spans outside the header and footer zones."""
    out = []
    for page in doc:
        h = page.rect.height
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                for sp in ln["spans"]:
                    if not sp["text"].strip():
                        continue
                    y = sp["origin"][1]
                    if h * 0.06 < y < h * 0.90:
                        out.append(sp)
    return out


def _check_type_size(spans: list[dict]) -> FilingCheck:
    c = FilingCheck("DB-002", "Type 12 point or larger",
                    "N.D.R.Civ.P. 56(c)(2)(B)", Status.PASS)
    if not spans:
        c.status = Status.UNDETERMINED
        c.message = "No text to measure."
        return c
    weights = Counter()
    for sp in spans:
        weights[round(point_size(sp), 1)] += len(sp["text"])
    body_size = weights.most_common(1)[0][0]
    small = sum(n for s, n in weights.items() if s < MIN_POINT - POINT_TOLERANCE)
    share = small / sum(weights.values())
    if body_size < MIN_POINT - POINT_TOLERANCE:
        c.status, c.level = Status.FAIL, Level.RULE
        c.message = (f"The body text is {body_size:g} point; the rule requires "
                     "12 point or larger.")
    elif share > 0.02:
        c.status, c.level = Status.FAIL, Level.RULE
        sizes = sorted(s for s in weights if s < MIN_POINT - POINT_TOLERANCE)
        c.message = (f"{share:.0%} of the text is smaller than 12 point (sizes "
                     + ", ".join(f"{s:g}" for s in sizes[:4])
                     + "); footnotes and block quotations must be 12 point "
                     "too.")
    else:
        c.message = f"Body text is {body_size:g} point."
    return c


def _check_cpi(body) -> FilingCheck:
    c = FilingCheck("DB-003", "No more than 16 characters per inch",
                    "N.D.R.Civ.P. 56(c)(2)(B)", Status.PASS)
    if not body:
        c.status = Status.UNDETERMINED
        c.message = "No body text to measure."
        return c
    width = max(ln.x1 for ln in body) - min(ln.x0 for ln in body)
    full = [ln for ln in body if ln.x1 - ln.x0 >= width * FULL_LINE_FRACTION
            and len(ln.text) > 30]
    if len(full) < 3:
        c.status = Status.UNDETERMINED
        c.message = "Too few full lines to measure characters per inch."
        return c
    cpi = statistics.median(len(ln.text) / ((ln.x1 - ln.x0) / 72) for ln in full)
    if cpi > MAX_CPI:
        c.status, c.level = Status.FAIL, Level.RULE
        c.message = (f"About {cpi:.1f} characters per inch (spaces counted); "
                     "the limit is 16. The typeface is condensed or the "
                     "character spacing is tightened.")
    else:
        c.message = f"About {cpi:.1f} characters per inch."
    return c


_FURNITURE_PAGE = re.compile(r"^\s*(?:table\s+of\s+(?:contents|authorities|"
                             r"cases)|index\s+of\s+authorities)\s*$", re.I | re.M)
_DOT_LEADER = re.compile(r"(?:\.\s?){4,}|\u2026{2,}")
MIN_SINGLE_RUN = 3     # lines; a passage, not a stray pair


def _is_contact(text: str) -> bool:
    """An address, phone, e-mail, or bar-number line: contact furniture,
    single-spaced by convention, never running text."""
    return bool(_PHONE.search(text) or _EMAIL.search(text)
                or _BAR_ID.search(text) or _CITY_ZIP.search(text))


def _check_spacing(body, spans) -> FilingCheck:
    """Measured on running paragraph text only. Headings (bold), footnotes
    (smaller than the body type), tables of contents and authorities, and
    dot-leader lines are set single-spaced in nearly every brief; the rule's
    concern is the argument, and counting furniture would flag them all."""
    c = FilingCheck("DB-004", "Double-spaced (quotations excepted)",
                    "N.D.R.Civ.P. 56(c)(2)(B)", Status.PASS)
    size = (Counter(round(point_size(s), 1) for s in spans).most_common(1)[0][0]
            if spans else 12.0)
    furniture_pages = {ln.page for ln in body if _FURNITURE_PAGE.match(ln.text)}
    # The caption page is furniture too: party columns, bracket rules, case
    # numbers, counsel blocks. In a brief of any length the argument is
    # elsewhere; a one- or two-page brief keeps page 1's text after the title.
    if body and max(ln.page for ln in body) >= 3:
        furniture_pages.add(1)
    text = [ln for ln in body
            if not ln.bold and ln.size >= size - 0.5
            and ln.page not in furniture_pages
            and not _DOT_LEADER.search(ln.text)
            and not _is_contact(ln.text)]
    margin = min((ln.x0 for ln in text), default=0)
    pairs = []          # (leading, indented, page)
    for a, b in zip(text, text[1:]):
        gap = b.y - a.y
        if a.page != b.page or not 0 < gap < size * 4:
            pairs.append(None)          # breaks a run
            continue
        indented = a.x0 > margin + INDENT_PT and b.x0 > margin + INDENT_PT
        pairs.append((gap, indented, a.page))
    plain = [p for p in pairs if p and not p[1]]
    if len(plain) < 4:
        c.status = Status.UNDETERMINED
        c.message = "Too few lines of running text to measure spacing."
        return c
    single = [p for p in plain if p[0] < size * SINGLE_SPACED_RATIO]
    if len(single) > len(plain) / 2:
        c.status, c.level = Status.FAIL, Level.RULE
        c.message = (f"The body text is single-spaced (about "
                     f"{statistics.median(p[0] for p in plain):.0f}-point "
                     "baseline spacing); the rule requires double spacing.")
        c.pages = sorted({p[2] for p in single})
        return c
    # Runs of consecutive single-spaced, unindented pairs.
    runs, cur = [], []
    for p in pairs:
        if p and not p[1] and p[0] < size * SINGLE_SPACED_RATIO:
            cur.append(p)
        else:
            if len(cur) >= MIN_SINGLE_RUN - 1:
                runs.append(cur)
            cur = []
    if len(cur) >= MIN_SINGLE_RUN - 1:
        runs.append(cur)
    if runs:
        c.status, c.level = Status.FAIL, Level.RULE
        c.pages = sorted({p[2] for r in runs for p in r})
        c.message = ("Single-spaced passage(s) at the margin on page(s) "
                     + ", ".join(map(str, c.pages))
                     + ". Only quotations may be single-spaced, and they must "
                     "be indented.")
    elif any(p and p[1] for p in pairs):
        c.message = ("Double-spaced; single spacing appears only in indented "
                     "quotations.")
    else:
        c.message = "Double-spaced."
    return c
