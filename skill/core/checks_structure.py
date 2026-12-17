"""Structural checks for district-court e-filing.

Caption, case number, paragraph numbering, signature block, and one document
per file. These are the Appendix K grounds a clerk can see by reading the
document, as opposed to the rendering grounds in ``checks_rendering``.

Sources:

* N.D.R.Civ.P. 10(a) (made applicable to motions and other documents by
  7(b)(2)) — caption with the court's name and the county.
* N.D.R.Ct. 3.1(b) — signature block contents; 3.1(e) — file number on the
  front page, upper right.
* N.D.R.Ct. 3.5(b)(2) and App. K(c)(11) — numbered paragraphs, with the
  exemptions the court's "Guidelines for Paragraph Numbering" (2018) list.
* App. K(a)(1), (a)(3), (c)(1), (c)(3), (c)(5), (c)(7), (c)(8).
* N.D. Sup. Ct. Admin. R. 6 — which counties make up each judicial district.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from core.court_classifier import (
    COUNTIES,
    COUNTY_CODES,
    Court,
    DocType,
    FilingIdentity,
    identify_filing,
)
from core.checks_rendering import _ocr_pages
from core.filing_models import FilingCheck, Level, Status

try:
    import fitz
except ImportError:  # pragma: no cover - environment-dependent
    fitz = None

# N.D. Sup. Ct. Admin. R. 6, § 1 (retrieved 2026-10-08 from the ndlaw corpus;
# effective Jan. 1, 2014, amended Aug. 11, 2021).
JUDICIAL_DISTRICTS = {
    "Northwest": ("Divide", "McKenzie", "Williams"),
    "North Central": ("Burke", "Mountrail", "Ward"),
    "Northeast": ("Benson", "Bottineau", "Cavalier", "McHenry", "Pembina",
                  "Pierce", "Ramsey", "Renville", "Rolette", "Towner", "Walsh"),
    "Northeast Central": ("Grand Forks", "Nelson"),
    "East Central": ("Cass", "Steele", "Traill"),
    "Southeast": ("Barnes", "Dickey", "Eddy", "Foster", "Griggs", "Kidder",
                  "LaMoure", "Logan", "McIntosh", "Ransom", "Richland",
                  "Sargent", "Stutsman", "Wells"),
    "South Central": ("Burleigh", "Emmons", "Grant", "McLean", "Mercer",
                      "Morton", "Oliver", "Sioux", "Sheridan"),
    "Southwest": ("Adams", "Billings", "Bowman", "Dunn", "Golden Valley",
                  "Hettinger", "Slope", "Stark"),
}
DISTRICT_OF = {c: d for d, cs in JUDICIAL_DISTRICTS.items() for c in cs}


# ---------------------------------------------------------------------------
# Line model
# ---------------------------------------------------------------------------

@dataclass
class Line:
    page: int          # 1-indexed
    x0: float
    x1: float
    y: float           # baseline
    text: str
    page_width: float
    page_height: float
    size: float = 0.0      # largest span size on the line
    bold: bool = False     # every span on the line is bold


def _lines(doc) -> list[Line]:
    out = []
    for pno, page in enumerate(doc, 1):
        rows: dict[float, list] = {}
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                spans = [s for s in ln["spans"] if s["text"].strip()]
                if not spans:
                    continue
                y = round(spans[0]["origin"][1], 0)
                rows.setdefault(y, []).extend(spans)
        for y in sorted(rows):
            # Spans on one baseline but far apart are separate columns (the
            # caption's left and right halves); keep them as separate lines.
            spans = sorted(rows[y], key=lambda s: s["bbox"][0])
            group = [spans[0]]
            for s in spans[1:]:
                if s["bbox"][0] - group[-1]["bbox"][2] > 40:
                    out.append(_mkline(pno, y, group, page))
                    group = [s]
                else:
                    group.append(s)
            out.append(_mkline(pno, y, group, page))
    return out


def point_size(sp: dict) -> float:
    """Type size as its height. MuPDF reports a span's size as the overall
    scale of its text matrix, so horizontally compressed type (Word's
    character "Scale: 85%") reads as smaller (12 x sqrt(0.85) = 11.06) though
    its height, which is what point size measures, is unchanged. The bbox
    spans ascender to descender, so dividing by that extent recovers it."""
    asc, desc = sp.get("ascender", 0), sp.get("descender", 0)
    h = sp["bbox"][3] - sp["bbox"][1]
    if asc > 0 > desc and h > 0:
        return h / (asc - desc)
    return sp["size"]


def _mkline(pno, y, spans, page) -> Line:
    text = " ".join(s["text"].strip() for s in spans)
    bold = all((s.get("flags", 0) & 16) or "bold" in s.get("font", "").lower()
               for s in spans)
    return Line(pno, spans[0]["bbox"][0], spans[-1]["bbox"][2], y,
                re.sub(r"\s+", " ", text), page.rect.width, page.rect.height,
                max(point_size(s) for s in spans), bold)


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def run_structure_checks(pdf_path: str | Path,
                         ident: Optional[FilingIdentity] = None) -> list[FilingCheck]:
    if fitz is None:
        return [FilingCheck("DS-001", "Caption identifies the court",
                            "N.D.R.Civ.P. 10(a)", Status.UNDETERMINED,
                            message="PyMuPDF is not installed; the structure "
                            "of the document was not checked.")]
    doc = fitz.open(str(pdf_path))
    if doc.needs_pass or doc.page_count == 0:
        return []
    if not doc[0].get_text().strip():
        doc.close()
        return [FilingCheck("DS-001", "Caption identifies the court and "
                            "document", "N.D.R.Civ.P. 10(a)", Status.UNDETERMINED,
                            message="The first page is an image with no text "
                            "layer, so the caption, case number, paragraph "
                            "numbering, and signature block could not be "
                            "checked. Check them by eye.", pages=[1])]
    ident = ident or identify_filing(doc[0].get_text())
    lines = _lines(doc)
    ocr = set(_ocr_pages(doc))
    checks = [
        _check_court(ident),
        _check_county(ident),
        _check_case_number(ident),
        _check_county_code(ident, 1 in ocr),
        _check_judicial_district(ident),
        _check_case_number_position(doc, ident),
        _check_cover_letter(ident),
    ]
    combined = _check_combined(doc, ident)
    first_doc_end = (min(combined.pages) - 1 if combined.failed and combined.pages
                     else doc.page_count)
    checks += [
        combined,
        _check_paragraphs(doc, lines, ident, ocr),
        _check_signature(doc, lines, ident, max(first_doc_end, 1), ocr),
    ]
    doc.close()
    return checks


# ---------------------------------------------------------------------------
# Caption and case number
# ---------------------------------------------------------------------------

def _check_court(ident: FilingIdentity) -> FilingCheck:
    c = FilingCheck("DS-001", "Caption identifies the court and document",
                    "N.D.R.Civ.P. 10(a)", Status.PASS)
    if ident.court is Court.UNKNOWN:
        c.status = Status.UNDETERMINED
        c.message = ("The first page does not carry a recognizable district-"
                     "court caption (State of North Dakota, In District Court, "
                     "the county), so the court and document could not be "
                     "identified. Check the caption by eye.")
    elif ident.doc_type is DocType.UNKNOWN:
        c.status = Status.UNDETERMINED
        c.message = ("District-court caption found, but no document title "
                     "after the parties; checks that depend on the document "
                     "type could not run.")
    else:
        c.message = (f"{ident.court.value.title()} court; "
                     f"{ident.doc_type.value.replace('_', ' ')}"
                     + (f" — “{ident.title}”" if ident.title else "")
                     + ".")
    return c


def _check_county(ident: FilingIdentity) -> FilingCheck:
    c = FilingCheck("DS-002", "Caption names the county",
                    "N.D.R.Civ.P. 10(a); App. K(a)(1)", Status.PASS)
    if ident.doc_type is DocType.LETTER:
        c.message = "Not applicable to correspondence."
        return c
    if ident.county:
        c.message = f"County of {ident.county}."
        return c
    c.status, c.level = Status.FAIL, Level.FIX
    c.message = "The caption does not name the county."
    if ident.case_number and 1 <= ident.case_number.county_code <= len(COUNTIES):
        c.message += (f" The case number's county code "
                      f"({ident.case_number.county_code:02d}) is "
                      f"{COUNTIES[ident.case_number.county_code - 1]} County.")
    return c


def _check_case_number(ident: FilingIdentity) -> FilingCheck:
    c = FilingCheck("DS-003", "Case number on the document",
                    "N.D.R.Ct. 3.1(e); App. K(c)(5)", Status.PASS)
    if ident.case_number:
        c.message = f"Case No. {ident.case_number.raw}."
    elif ident.case_number_malformed:
        c.status, c.level = Status.FAIL, Level.FIX
        c.message = (f"“{ident.case_number_malformed}” is not a "
                     "district-court case number (form CC-YYYY-TT-NNNNN, e.g. "
                     "09-2099-CV-00123).")
    elif ident.doc_type is DocType.COMPLAINT:
        # A complaint or petition may open the case, before a number exists.
        c.status, c.level = Status.FAIL, Level.INFO
        c.message = ("No case number on the first page. If this document "
                     "opens the case, none has been assigned yet; otherwise "
                     "add it in the upper right of the front page.")
    else:
        c.status, c.level = Status.FAIL, Level.FIX
        c.message = ("No case number on the first page. Every document "
                     "filed after the case is opened must bear it, in the "
                     "upper right of the front page.")
    return c


def _check_county_code(ident: FilingIdentity, scanned: bool = False) -> FilingCheck:
    c = FilingCheck("DS-004", "Case number matches the county",
                    "App. K(a)(1)", Status.PASS)
    match = ident.county_code_matches
    if match is None:
        c.message = "Not checked: county or case number missing."
        return c
    if match:
        c.message = (f"Code {ident.case_number.county_code:02d} is "
                     f"{ident.county} County.")
        return c
    code = ident.case_number.county_code
    named = COUNTIES[code - 1] if 1 <= code <= len(COUNTIES) else "no county"
    if scanned:
        # OCR misreads digits ("01" as "91"); a mismatch read from a scan is
        # not evidence the filer typed it.
        c.status, c.level = Status.UNDETERMINED, Level.FIX
        c.message = (f"The caption names {ident.county} County, but the case "
                     f"number reads {ident.case_number.raw} ({named}) in the "
                     "OCR text layer, which may have misread it. Check the "
                     "case number by eye.")
        return c
    c.status, c.level = Status.FAIL, Level.FIX
    c.message = (f"The caption names {ident.county} County "
                 f"(code {COUNTY_CODES[ident.county]:02d}), but case number "
                 f"{ident.case_number.raw} begins {code:02d} ({named}). "
                 "One of them is wrong.")
    return c


def _check_judicial_district(ident: FilingIdentity) -> FilingCheck:
    c = FilingCheck("DS-005", "Judicial district matches the county",
                    "N.D. Sup. Ct. Admin. R. 6; App. K(a)(1)", Status.PASS)
    if not (ident.county and ident.judicial_district):
        c.message = "Not checked: county or judicial district not named."
        return c
    right = DISTRICT_OF.get(ident.county)
    if right is None or right.lower() == ident.judicial_district.lower():
        c.message = f"{ident.county} County is in the {right} Judicial District."
        return c
    c.status, c.level = Status.FAIL, Level.MAY
    c.message = (f"{ident.county} County is in the {right} Judicial District, "
                 f"not {ident.judicial_district}.")
    return c


def _check_case_number_position(doc, ident: FilingIdentity) -> FilingCheck:
    c = FilingCheck("DS-006", "Case number in the upper right of page 1",
                    "N.D.R.Ct. 3.1(e)", Status.PASS)
    if not ident.case_number:
        c.message = "Not checked: no case number."
        return c
    page = doc[0]
    hits = page.search_for(ident.case_number.raw)
    if not hits:
        c.status = Status.UNDETERMINED
        c.message = "The case number's position on the page could not be found."
        return c
    r = hits[0]
    right = r.x1 > page.rect.width * 0.55
    upper = r.y0 < page.rect.height * 0.40
    if right and upper:
        c.message = "Upper right of the first page."
        return c
    c.status, c.level = Status.FAIL, Level.MAY
    where = (("upper" if upper else "lower") + " "
             + ("right" if right else "left"))
    c.message = (f"The case number is in the {where} of the first page; Rule "
                 "3.1(e) puts it in the upper right-hand portion.")
    return c


# ---------------------------------------------------------------------------
# One document per file
# ---------------------------------------------------------------------------

def _check_cover_letter(ident: FilingIdentity) -> FilingCheck:
    c = FilingCheck("DS-007", "No correspondence to the clerk",
                    "App. K(c)(7)", Status.PASS, message="Not a letter.")
    if ident.doc_type is DocType.LETTER:
        c.status, c.level = Status.FAIL, Level.FIX
        c.message = ("The file begins with a letter. Correspondence asking the "
                     "clerk to act (cover letters, requests for copies) may "
                     "not be filed; use the portal's filing comments instead.")
    return c


_EXHIBIT = re.compile(r"^\s*(?:exhibit|attachment|appendix)\s+[a-z0-9]{1,3}\s*$",
                      re.I | re.M)
_SERVICE_HEADING = re.compile(
    r"^\s*(?:certificate|affidavit|declaration|proof)\s+of\s+(?:\w+\s+)?"
    r"service\s*$", re.I | re.M)


def _check_combined(doc, ident: FilingIdentity) -> FilingCheck:
    """A second caption, an exhibit cover, or a service certificate inside
    the file means more than one document. App. K(c)(1) names the usual
    pairs; App. K(c)(2) allows one: a judgment attached to its notice of
    entry."""
    c = FilingCheck("DS-008", "One document per file", "App. K(a)(3), (c)(1)",
                    Status.PASS, message="One document.")
    found = []   # (page, description)
    first_title = ident.title
    for pno, page in enumerate(doc, 1):
        text = page.get_text()
        top = "\n".join(text.splitlines()[:12])
        if pno > 1:
            sub = identify_filing(text)
            if (sub.court is Court.DISTRICT and sub.title
                    and sub.title != first_title):
                if not (ident.doc_type is DocType.NOTICE_OF_ENTRY
                        and sub.doc_type is DocType.PROPOSED_ORDER):
                    found.append((pno, f"a second captioned document, "
                                       f"“{sub.title}”"))
                    continue
            if sub.doc_type is DocType.LETTER and re.search(r"^dear\b", text,
                                                            re.I | re.M):
                found.append((pno, "a letter"))
                continue
            if _EXHIBIT.search(top):
                found.append((pno, "an exhibit"))
                continue
        if ident.doc_type is DocType.LETTER and pno == 1:
            continue
        if (ident.doc_type is not DocType.CERTIFICATE_OF_SERVICE
                and _SERVICE_HEADING.search(text)
                and not (pno == 1 and ident.doc_type is DocType.UNKNOWN)):
            found.append((pno, "a certificate of service"))
    if ident.doc_type is DocType.LETTER and doc.page_count > 1 and not found:
        found.append((2, "the document the letter encloses"))
    # Report each distinct addition once, at its first page.
    seen, uniq = set(), []
    for p, what in found:
        if what not in seen:
            seen.add(what)
            uniq.append((p, what))
    if uniq:
        c.status, c.level = Status.FAIL, Level.FIX
        c.pages = [p for p, _ in uniq]
        c.message = ("This file holds more than one document: "
                     + "; ".join(f"{w} (page {p})" for p, w in uniq)
                     + ". File each document separately, with exhibits as "
                     "their own filings.")
    return c


# ---------------------------------------------------------------------------
# Paragraph numbering
# ---------------------------------------------------------------------------

_LABEL = re.compile(
    r"^(?:\[\s*¶?\s*(?P<a>\d+)\s*\]|¶\s*(?P<b>\d+)\b|(?P<c>\d+)\.\s|"
    r"\[\s*¶?\s*(?P<r>[IVXLC]+)\s*\]|(?P<r2>[IVXLC]+)\.\s)")
# An OCR layer misreads the brackets of "[2]" as "[(2]", "[{]2]", or "{2]",
# often after stray dashes. At least one square or curly bracket is required,
# so a list item "(2)" never reads as a paragraph number.
_OCR_LABEL = re.compile(
    r"^[\s\-—–_.‘’'\"]{0,8}(?=[^\n]{0,4}[\[\]{}])[\[({|]{1,2}[\s\[\]({|¶]{0,3}?"
    r"(?P<n>\d{1,3})\s*[\])}|]{1,2}\.?(?=\s)")
_LIST_ITEM = re.compile(r"^(?:[•●▪–\-*]|\([a-z0-9]{1,3}\)|"
                        r"[a-z]\.\s)")
# Case matters for "Dated": a wrapped body line can begin "dated March 3,
# 2024" mid-sentence. The date line of a signature block is capitalized and
# short; _is_sig_start enforces the length.
_SIG_START = re.compile(r"^(?:Dated\b|DATED\b|(?i:respectfully\s+submitted)|/s/|"
                        r"(?i:by\s+the\s+court)|_{8,})")


def _is_sig_start(ln: "Line") -> bool:
    return bool(_SIG_START.match(ln.text)) and len(ln.text) < 70

# Documents the paragraph-numbering guide exempts, or that carry no body.
_PARA_EXEMPT = {DocType.LETTER: "correspondence to the clerk is a separate "
                "problem (DS-007)",
                DocType.SUMMONS: "a summons is a prescribed form"}


def _is_heading(ln: Line) -> bool:
    letters = [ch for ch in ln.text if ch.isalpha()]
    if len(letters) < 3 or len(ln.text) > 80:
        return False
    return sum(ch.isupper() for ch in letters) / len(letters) > 0.8


# A line that closes a caption: the party designations and the case number.
_CAPTION_END = re.compile(
    r"^\)?\s*(?:(?:and\s+)?(?:plaintiffs?|defendants?|petitioners?|respondents?|"
    r"appellants?|appellees?|intervenors?|garnishees?|movants?)\s*[,.;:]?\s*\)?"
    r"|(?:case|file|civil|criminal)\s+(?:no\.?|number)\b.*)$", re.I)


def _label(text: str):
    """(label text, arabic number or None, roman) for a numbered paragraph,
    or None."""
    m = _LABEL.match(text)
    if m:
        g = m.groupdict()
        n = g["a"] or g["b"] or g["c"]
        return m.group(0).strip(), (int(n) if n else None), bool(g["r"] or g["r2"])
    m = _OCR_LABEL.match(text)
    if m:
        return m.group(0).strip(), int(m.group("n")), False
    return None


def _body_start(lines: list[Line], ident: FilingIdentity) -> int:
    """Index of the first body line. After the title when it can be found;
    OCR often splits a title across lines it cannot be matched on, and then
    the caption must not be read as body text: start at page 1's first
    numbered paragraph, or after its last caption line (a party designation
    or the case number)."""
    words = ident.title.split()[-3:] if ident.title else []
    if words:
        tail = " ".join(words)
        for i, ln in enumerate(lines):
            if ln.page == 1 and ln.text.endswith(tail):
                return i + 1
    page1 = [i for i, ln in enumerate(lines) if ln.page == 1]
    for i in page1:
        if _label(lines[i].text):
            return i
    ends = [i for i in page1 if _CAPTION_END.match(lines[i].text)]
    return ends[-1] + 1 if ends else 0


def _body(lines: list[Line], ident: FilingIdentity) -> list[Line]:
    """Body lines: after the caption on page 1, before the signature block,
    outside header and footer zones."""
    if not lines:
        return []
    start = _body_start(lines, ident)
    body = []
    for ln in lines[start:]:
        if _is_sig_start(ln):
            break
        if ln.y > ln.page_height * 0.90 or ln.y < ln.page_height * 0.06:
            continue
        body.append(ln)
    return body


@dataclass
class Para:
    line: Line
    label: Optional[str]      # the label text, if numbered
    number: Optional[int]
    roman: bool
    heading: bool


def _ended_early(prev: Line, ln: Line, right: float) -> bool:
    """Did *prev* end a paragraph? Word wrap breaks a line only when the
    next word will not fit, so if *ln*'s first word would have fit in the
    space *prev* left, *prev* ended by choice: a paragraph break. A gap
    alone is not enough: ragged-right text leaves gaps as wide as a long
    word ("Cooperative" left 70 points in the fixtures)."""
    if not ln.text:
        return False
    char_w = (ln.x1 - ln.x0) / max(len(ln.text), 1)
    first = ln.text.split()[0]
    # Two characters of slack on top of the word and its space: average
    # character width underestimates capitals, and a miss here only
    # undercounts paragraphs, while a false start reports an unnumbered one.
    return right - prev.x1 > char_w * (len(first) + 3)


def _paragraphs(body: list[Line]) -> list[Para]:
    if not body:
        return []
    left = min(ln.x0 for ln in body if not _is_heading(ln))
    right = sorted(ln.x1 for ln in body)[int(len(body) * 0.9)]
    paras = []
    prev: Optional[Line] = None
    prev_kind = "start"        # start | heading | text | quote | list
    for i, ln in enumerate(body):
        m = _label(ln.text)
        heading = _is_heading(ln)
        indented = ln.x0 > left + 18
        # A block quotation is a run of indented lines; a first-line indent
        # is one indented line followed by lines at the margin.
        nxt = body[i + 1] if i + 1 < len(body) else None
        quote = (indented and not m and (
            prev_kind == "quote"
            or (nxt is not None and nxt.page == ln.page
                and nxt.x0 > left + 18 and not _label(nxt.text))))
        if heading and not m:
            prev, prev_kind = ln, "heading"
            continue
        if _LIST_ITEM.match(ln.text) and not m:
            prev, prev_kind = ln, "list"
            continue
        if quote and prev_kind in ("text", "quote"):
            prev, prev_kind = ln, "quote"
            continue
        if m:
            starts = True
        elif prev_kind in ("start", "heading"):
            starts = True
        elif prev_kind == "quote":
            starts = False        # continuation after a block quotation
        elif prev_kind == "list":
            starts = not indented and prev is not None and ln.x0 <= left + 4
        else:
            starts = prev is not None and _ended_early(prev, ln, right)
        if starts:
            label, num, roman = m if m else (None, None, False)
            paras.append(Para(ln, label, num, roman, heading))
        prev, prev_kind = ln, "text"
    return paras


def _check_paragraphs(doc, lines: list[Line], ident: FilingIdentity,
                      ocr: frozenset | set = frozenset()) -> FilingCheck:
    """Numbered paragraphs. Clerks accepted filings that miss this (a 2026
    calibration on accepted record items), so a finding is MAY at most: the
    clerk may reject, not likely will."""
    c = FilingCheck("DS-009", "Paragraphs numbered",
                    "N.D.R.Ct. 3.5(b)(2); App. K(c)(11)", Status.PASS)
    if ident.doc_type in _PARA_EXEMPT:
        c.message = "Exempt: " + _PARA_EXEMPT[ident.doc_type] + "."
        return c
    if not lines:
        c.status = Status.UNDETERMINED
        c.message = "No text layer; paragraph numbering could not be checked."
        return c
    paras = _paragraphs(_body(lines, ident))
    if len(paras) <= 1 and doc.page_count <= 1:
        c.message = ("Exempt: a single paragraph on a single page need not be "
                     "numbered.")
        return c
    if not paras:
        c.status = Status.UNDETERMINED
        c.message = "No body paragraphs were found to check."
        return c
    numbered = [p for p in paras if p.label]
    unnumbered = [p for p in paras if not p.label]
    roman = [p for p in numbered if p.roman]
    fails: list[tuple[Level, str, list[int]]] = []

    if not numbered:
        fails.append((Level.MAY, f"none of the {len(paras)} body paragraphs "
                      "is numbered", [paras[0].line.page]))
    elif len(unnumbered) >= 2:
        fails.append((Level.MAY, f"{len(unnumbered)} of {len(paras)} body "
                      "paragraphs are unnumbered, beginning “"
                      + unnumbered[0].line.text[:50] + "”",
                      sorted({p.line.page for p in unnumbered})))
    elif unnumbered:
        fails.append((Level.INFO, "one paragraph appears unnumbered (it may "
                      "continue a paragraph after a quotation): “"
                      + unnumbered[0].line.text[:50] + "”",
                      [unnumbered[0].line.page]))
    if roman:
        fails.append((Level.MAY, "paragraphs are numbered with roman numerals ("
                      + ", ".join(p.label for p in roman[:3])
                      + "); the rule requires arabic numerals",
                      sorted({p.line.page for p in roman})))
    arabic = [p for p in numbered if p.number is not None]
    if arabic:
        nums = [p.number for p in arabic]
        if nums[0] != 1:
            fails.append((Level.MAY, f"numbering begins at {nums[0]}, not 1",
                          [arabic[0].line.page]))
        dups = sorted({n for n in nums if nums.count(n) > 1})
        if dups:
            fails.append((Level.MAY, "number(s) used twice: "
                          + ", ".join(map(str, dups)),
                          [p.line.page for p in arabic if p.number in dups]))
        gaps = [(a, b) for a, b in zip(nums, nums[1:]) if b > a + 1]
        if gaps:
            fails.append((Level.MAY, "numbering skips "
                          + "; ".join(f"from {a} to {b}" for a, b in gaps[:3]),
                          [arabic[nums.index(gaps[0][1])].line.page]))
    # The caption's left edge is the page margin; body text may be indented
    # as a whole, so its own left edge is no reference.
    margin = min(ln.x0 for ln in lines if ln.page == 1)
    indented = [p for p in numbered if p.line.x0 > margin + 18]
    if indented and len(indented) == len(numbered):
        fails.append((Level.INFO, "paragraph numbers are indented; the "
                      "court's guide places them at the left margin",
                      sorted({p.line.page for p in indented})))
    heads = [p for p in numbered if p.heading]
    if heads:
        fails.append((Level.INFO, "a heading carries a paragraph number (“"
                      + heads[0].line.text[:40] + "”); headings should "
                      "not be numbered", [heads[0].line.page]))
    if not fails:
        c.message = (f"{len(paras)} body paragraphs, numbered "
                     f"{arabic[0].label if arabic else ''}"
                     f"–{arabic[-1].label if arabic else ''}.")
        return c
    order = [Level.FIX, Level.MAY, Level.RULE, Level.INFO]
    worst = min(fails, key=lambda f: order.index(f[0]))[0]
    c.pages = sorted({p for f in fails for p in f[2]})
    found = "; ".join(f[1] for f in fails)
    body_pages = {p.line.page for p in paras}
    if worst is not Level.INFO and body_pages and body_pages <= ocr:
        # An OCR layer misreads paragraph numbers and splits captions into
        # fragments, so what it shows is not evidence about the document.
        c.status, c.level = Status.UNDETERMINED, worst
        c.message = ("Paragraph numbering could not be checked reliably: the "
                     "text is an OCR layer over a scan, which misreads "
                     "paragraph numbers. Check the numbering by eye. The OCR "
                     f"text suggested: {found}.")
        return c
    c.status, c.level = Status.FAIL, worst
    c.message = "Paragraph numbering: " + found + "."
    return c


# ---------------------------------------------------------------------------
# Signature block
# ---------------------------------------------------------------------------

_PHONE = re.compile(r"\(?\b\d{3}\)?[\s.\-]*\d{3}[\s.\-]\d{4}\b")
_EMAIL = re.compile(r"\b[\w.+\-]+@[\w\-]+(?:\.[\w\-]+)+\b")
_BAR_ID = re.compile(r"\b(?:N\.?\s?D\.?\s*)?(?:ID|I\.D\.|Bar|BLE|License|"
                     r"Lic\.|Attorney)\s*(?:No\.?|Number|#)?\s*:?\s*#?\s*\d{3,6}\b"
                     r"|\bN\.?\s?D\.?\s*#\s*\d{3,6}\b"
                     # "Jane Q. Lawyer (#01234)", "(ND #01234)", "(ID 01234)"
                     r"|\(\s*(?:N\.?\s?D\.?\s*)?(?:ID\s*)?#?\s*\d{4,6}\s*\)", re.I)
_STREET = re.compile(r"\b(?:\d+\s+[\w.\s]{2,40}?\b(?:street|st\.?|avenue|ave\.?|"
                     r"road|rd\.?|drive|dr\.?|boulevard|blvd\.?|lane|ln\.?|way|"
                     r"court|ct\.?|place|pl\.?|parkway|pkwy\.?|highway|hwy\.?)"
                     r"\b|p\.?\s?o\.?\s+box\s+\d+|suite\s+\d+)", re.I)
_CITY_ZIP = re.compile(r"\b[A-Z][A-Za-z.\s]+,?\s+(?:ND|N\.D\.|North Dakota|[A-Z]{2})"
                       r"\s+\d{5}(?:-\d{4})?\b")
_SELF_REP = re.compile(r"self[- ]represented|pro\s+se\b|pro\s+per\b|"
                       r"without\s+(?:an\s+)?(?:attorney|counsel)", re.I)
# A lawyer's block: "Attorney for", "State's Attorney", "Assistant Attorney
# General", "Attorneys at Law", "Esq.", or a bar number.
_ATTORNEY = re.compile(r"\battorneys?\b|\besq\.?(?:\s|$)|\bcounsel\s+for\b|"
                       r"\blaw\s+(?:firm|office)", re.I)
_SIGNED = re.compile(r"(?:^|\s)/s/\s*\S|\bs/\s*[A-Z]", re.M)
_BLANK_LINE = re.compile(r"_{8,}")

# Who signs instead of a party: a judge, or the clerk.
_COURT_SIGNS = {DocType.PROPOSED_ORDER}


def _signature_region(doc, lines: list[Line], last_page: int):
    """(text, page, y) of the filer's signature block: from the first
    'Dated' / 'Respectfully submitted' / '/s/' line after page 1's title,
    through the end of that page, and on through the next page when the
    block starts in the bottom third (a block split by a page break). Only
    pages up to *last_page* count, so a second document stapled on (a
    proposed order with its judge's line) is not mistaken for the filer's
    signature."""
    for i, ln in enumerate(lines):
        if ln.page > last_page:
            break
        if _is_sig_start(ln) or _SIGNED.search(ln.text):
            pages = {ln.page}
            if ln.y > ln.page_height * 0.66 and ln.page < last_page:
                pages.add(ln.page + 1)
            region = [x for x in lines[i:] if x.page in pages]
            return ("\n".join(x.text for x in region), ln.page, ln.y)
    return None


def _drawn_mark(doc, page_no: int, y0: float) -> bool:
    """A drawn or pasted signature: curves or an image below y0."""
    page = doc[page_no - 1]
    for d in page.get_drawings():
        if d["rect"].y0 >= y0 - 4 and any(it[0] == "c" for it in d["items"]):
            return True
    for img in page.get_images(full=True):
        for r in page.get_image_rects(img[0]):
            if r.y0 >= y0 - 4 and r.height < page.rect.height * 0.3:
                return True
    return False


def _check_signature(doc, lines: list[Line], ident: FilingIdentity,
                     first_doc_end: Optional[int] = None,
                     ocr: frozenset | set = frozenset()) -> FilingCheck:
    """Signature block. Like DS-009, MAY at most: clerks accepted filings
    whose blocks lack an item."""
    c = FilingCheck("DS-010", "Signature block complete",
                    "N.D.R.Ct. 3.1(b); App. K(c)(3), (c)(8)", Status.PASS)
    if ident.doc_type in _COURT_SIGNS:
        c.message = ("A proposed order is signed by the judge; its blank "
                     "signature line is expected.")
        return c
    if ident.doc_type is DocType.LETTER:
        c.message = "Not applicable to correspondence."
        return c
    first_doc_end = first_doc_end or doc.page_count
    region = _signature_region(doc, lines, first_doc_end)
    if region is None:
        if ocr:
            c.status, c.level = Status.UNDETERMINED, Level.MAY
            c.message = ("No signature block was found in the OCR text layer, "
                         "which may have misread it. Check the signature by eye.")
            return c
        c.status, c.level = Status.FAIL, Level.MAY
        c.message = ("No signature block found (no “/s/”, date line, "
                     "or signature line).")
        return c
    text, page_no, y0 = region
    scanned = page_no in ocr
    # On a scan the whole page is an image, so a handwritten signature is
    # neither text nor a separate mark: its presence cannot be read.
    signed = (bool(_SIGNED.search(text)) or _drawn_mark(doc, page_no, y0)
              or scanned)
    problems = []
    if not signed:
        if _BLANK_LINE.search(text):
            problems.append((Level.MAY, "the signature line is blank — "
                             "add “/s/ Name” or a signature"))
        else:
            problems.append((Level.MAY, "no “/s/” or signature mark "
                             "found above the typed name"))
    # Role only from what the block says. A missing "Attorney for" line does
    # not make the signer self-represented: a prosecutor's block may read
    # only "State's Attorney's Office".
    if _SELF_REP.search(text):
        role = "self"
    elif _ATTORNEY.search(text) or _BAR_ID.search(text):
        role = "attorney"
    else:
        role = "unknown"
    blocks = _split_signers(text)
    needed = (("address", "telephone number", "service e-mail address",
               "Board of Law Examiners ID number") if role == "attorney"
              else ("address", "telephone number"))
    best_missing = None
    for b in blocks:
        have = {
            "address": bool(_STREET.search(b) or _CITY_ZIP.search(b)),
            "telephone number": bool(_PHONE.search(b)),
            "service e-mail address": bool(_EMAIL.search(b)),
            "Board of Law Examiners ID number": bool(_BAR_ID.search(b)),
        }
        missing = [k for k in needed if not have[k]]
        if best_missing is None or len(missing) < len(best_missing):
            best_missing = missing
    if best_missing:
        who = {"self": "self-represented party's", "attorney": "attorney's",
               "unknown": "signer's"}[role]
        problems.append((Level.MAY, f"the {who} signature block lacks the "
                         + _join(best_missing)))
    c.pages = [page_no]
    if not problems:
        c.message = ("Signed; "
                     + ("attorney block has address, telephone, service "
                        "e-mail, and bar ID." if role == "attorney" else
                        "block has name, address, and telephone.")
                     + (" (Read from an OCR layer; whether it is signed was "
                        "not checked.)" if scanned else ""))
        return c
    found = "; ".join(m for _, m in problems)
    if scanned:
        c.status, c.level = Status.UNDETERMINED, Level.MAY
        c.message = ("Signature block could not be checked reliably: the text "
                     "is an OCR layer over a scan. Check it by eye. The OCR "
                     f"text suggested: {found}.")
        return c
    c.status, c.level = Status.FAIL, Level.MAY
    c.message = "Signature: " + found + "."
    return c


def _split_signers(text: str) -> list[str]:
    """One block per signer; a block starts at each '/s/'."""
    parts = re.split(r"(?=(?:^|\n)\s*/s/)", text)
    parts = [p for p in parts if p.strip()]
    return parts or [text]


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]
