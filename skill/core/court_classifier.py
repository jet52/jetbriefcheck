"""Identify the court, case, and document type of a North Dakota filing.

The caption decides which rules apply, so this reads only the caption: the
top of the first page, up to and including the document title. Three things
come out of it:

* **Court.** A Supreme Court brief's cover also carries the district case
  number and names the district court it appeals from (21 of the 23 filed
  briefs in test-data/ do both), so a district signal alone proves nothing.
  An "in the Supreme Court" heading wins; "district court" plus a county or
  judicial district is a district filing only when that heading is absent.
* **Case.** District case numbers read ``CC-YYYY-TT-NNNNN``: county code
  (counties numbered alphabetically, 01 Adams to 53 Williams), year, case
  type, sequence. Appendix K(c)(5) says leading zeroes are not required, so
  ``9-2099-CV-101`` is the same number as ``09-2099-CV-00101``.
* **Document type**, from the title line.

Like ``brief_classifier``, UNKNOWN is a real outcome. When the caption does
not say, the classifier declines rather than guessing, and every check that
depends on the answer reports *not determined*.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Court(Enum):
    SUPREME = "supreme"
    DISTRICT = "district"
    UNKNOWN = "unknown"


class CaseType(Enum):
    CIVIL = "civil"
    CRIMINAL = "criminal"
    JUVENILE = "juvenile"    # recognized, but outside this checker's scope
    UNKNOWN = "unknown"


class DocType(Enum):
    MOTION = "motion"
    NOTICE_OF_MOTION = "notice_of_motion"
    BRIEF = "brief"
    PROPOSED_ORDER = "proposed_order"     # an order or judgment drafted by a party
    NOTICE_OF_ENTRY = "notice_of_entry_of_judgment"
    CERTIFICATE_OF_SERVICE = "certificate_of_service"
    STIPULATION = "stipulation"
    DECLARATION = "declaration"           # declarations and affidavits
    COMPLAINT = "complaint"               # complaints and petitions
    ANSWER = "answer"
    SUMMONS = "summons"
    NOTICE_OF_APPEARANCE = "notice_of_appearance"
    NOTICE = "notice"                     # any other notice
    LETTER = "letter"
    OTHER = "other"
    UNKNOWN = "unknown"


class BriefKind(Enum):
    PRINCIPAL = "principal"   # brief in support
    ANSWER = "answer"         # answer brief, brief in opposition, response
    REPLY = "reply"


# Counties in the order that gives each its two-digit code. Verified
# 2026-10-07 against case numbers cited in ND Supreme Court opinions: every
# prefix found (08, 09, 13, 18, 21, 27, 30, 47, 51, 52) matched this order.
COUNTIES = (
    "Adams", "Barnes", "Benson", "Billings", "Bottineau", "Bowman", "Burke",
    "Burleigh", "Cass", "Cavalier", "Dickey", "Divide", "Dunn", "Eddy",
    "Emmons", "Foster", "Golden Valley", "Grand Forks", "Grant", "Griggs",
    "Hettinger", "Kidder", "LaMoure", "Logan", "McHenry", "McIntosh",
    "McKenzie", "McLean", "Mercer", "Morton", "Mountrail", "Nelson", "Oliver",
    "Pembina", "Pierce", "Ramsey", "Ransom", "Renville", "Richland", "Rolette",
    "Sargent", "Sheridan", "Sioux", "Slope", "Stark", "Steele", "Stutsman",
    "Towner", "Traill", "Walsh", "Ward", "Wells", "Williams",
)
COUNTY_CODES = {name: i for i, name in enumerate(COUNTIES, 1)}

# Case-type codes seen in case numbers cited in ND opinions since 2005.
# Others exist; an unlisted code is reported as such, not guessed at.
CASE_TYPE_CODES = {
    "CR": CaseType.CRIMINAL,
    "CV": CaseType.CIVIL,
    "DM": CaseType.CIVIL,     # domestic relations
    "PR": CaseType.CIVIL,     # probate
    "MH": CaseType.CIVIL,     # mental health / civil commitment
    "JV": CaseType.JUVENILE,
}


@dataclass
class CaseNumber:
    raw: str
    county_code: int
    year: int
    type_code: str
    sequence: int

    @property
    def canonical(self) -> str:
        return (f"{self.county_code:02d}-{self.year}-{self.type_code}-"
                f"{self.sequence:05d}")


@dataclass
class FilingIdentity:
    court: Court = Court.UNKNOWN
    county: Optional[str] = None
    judicial_district: Optional[str] = None
    case_number: Optional[CaseNumber] = None
    # A "Case No." / "File No." label whose value is not a district number.
    case_number_malformed: Optional[str] = None
    case_type: CaseType = CaseType.UNKNOWN
    doc_type: DocType = DocType.UNKNOWN
    title: str = ""
    brief_kind: Optional[BriefKind] = None
    rule56: bool = False          # a brief on a summary-judgment motion
    signals: list[str] = field(default_factory=list)

    @property
    def county_code_matches(self) -> Optional[bool]:
        """None when either side is missing, so the check can say so."""
        if not (self.county and self.case_number):
            return None
        return COUNTY_CODES.get(self.county) == self.case_number.county_code


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

# The caption ends at the title; nothing past this many lines is caption.
CAPTION_LINES = 40


def identify_filing(first_page_text: str) -> FilingIdentity:
    lines = [_clean(ln) for ln in first_page_text.splitlines()]
    lines = [ln for ln in lines if ln][:CAPTION_LINES]
    head = "\n".join(lines)
    low = head.lower()
    ident = FilingIdentity()

    ident.court = _court(low, ident.signals)
    ident.county = _county(head)
    ident.judicial_district = _judicial_district(head)
    ident.case_number, ident.case_number_malformed = _case_number(head)
    if not (ident.case_number or ident.case_number_malformed):
        # An OCR layer can split a long caption into a line per word and push
        # the case number past the caption window; Rule 3.1(e) asks only that
        # it be on the front page.
        page = "\n".join(ln for ln in map(_clean, first_page_text.splitlines()) if ln)
        ident.case_number, ident.case_number_malformed = _case_number(page)
    ident.case_type = _case_type(ident.case_number, low, ident.signals)
    ident.title = _title(lines)
    if not ident.title and re.search(r"^dear\b", low, re.M):
        # A letter has no caption title, and its body names whatever it
        # encloses ("enclosed ... please find the Motion"), so it must be
        # recognized before the title patterns run on the whole head.
        ident.doc_type = DocType.LETTER
    else:
        ident.doc_type, ident.brief_kind = _doc_type(ident.title or head)
    ident.rule56 = (ident.doc_type is DocType.BRIEF
                    and "summary judgment" in ident.title.lower())
    if ident.title:
        ident.signals.append(f"title: {ident.title!r}")
    return ident


# ---------------------------------------------------------------------------
# Pieces
# ---------------------------------------------------------------------------

def _clean(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"[​‌‍﻿­]", "", s)
    s = re.sub(r"[‐-―−]", "-", s)
    return re.sub(r"\s+", " ", s).strip()


# A heading line, not a sentence: a district brief may open its first
# paragraph with "Supreme Court precedent ..." inside the caption window.
_SUPREME_HEADING = re.compile(
    r"^(?:in\s+the\s+)?supreme\s+court(?:,?\s+(?:of\s+)?(?:the\s+)?"
    r"(?:state\s+of\s+)?north\s+dakota)?\s*$", re.M)
_SUPREME_NO = re.compile(r"\bsupreme\s+court\s+(?:no|(?:case|file)\s+no|docket)\b")
_DISTRICT = re.compile(r"\bin\s+(?:the\s+)?district\s+court\b|\bdistrict\s+court\s*$",
                       re.M)


def _court(low: str, signals: list[str]) -> Court:
    # "Appeal from the District Court" on a Supreme Court cover must not
    # count as a district caption, so the supreme heading is tested first.
    if _SUPREME_HEADING.search(low) or _SUPREME_NO.search(low):
        signals.append("supreme: Supreme Court heading or docket label")
        return Court.SUPREME
    if _DISTRICT.search(low) and (re.search(r"\bcounty\b", low)
                                  or "judicial district" in low):
        signals.append("district: district-court heading with county or "
                       "judicial district")
        return Court.DISTRICT
    if _case_number(low.upper())[0] and re.search(r"\bcounty\b", low):
        signals.append("district: case number and county, no court heading")
        return Court.DISTRICT
    return Court.UNKNOWN


_COUNTY_ALT = "|".join(sorted((re.escape(c) for c in COUNTIES), key=len,
                              reverse=True))
_COUNTY_OF = re.compile(rf"\bcounty\s+of\s+({_COUNTY_ALT})\b", re.I)
_X_COUNTY = re.compile(rf"\b({_COUNTY_ALT})\s+county\b", re.I)


def _county(head: str) -> Optional[str]:
    m = _COUNTY_OF.search(head) or _X_COUNTY.search(head)
    if not m:
        return None
    found = m.group(1).lower().replace(" ", "")
    return next(c for c in COUNTIES if c.lower().replace(" ", "") == found)


def _judicial_district(head: str) -> Optional[str]:
    m = re.search(r"\b((?:north|south|east|west|northeast|northwest|southeast|"
                  r"southwest)(?:\s+central)?)\s+judicial\s+district\b",
                  head, re.I)
    return m.group(1).title() if m else None


# Bounded by "not a digit or letter" rather than \b, so "CASE NO._18-2099-CV-1"
# (an underscore is a word character) still matches; the type code may be
# lowercase ("09-2099-cv-00123") and OCR may space the hyphens or split the
# type code ("C V").
_CASE_NO = re.compile(r"(?<![0-9A-Za-z])(\d{1,2})\s?-\s?(\d{4})\s?-\s?([A-Za-z]\s?[A-Za-z])"
                      r"\s?-\s?(\d{1,5})(?![0-9])")
_CASE_LABEL = re.compile(r"\b(?:case|file|civil|criminal|civ\.|crim\.)\s*"
                         r"(?:no\.?|number|#)\s*:?\s*([^\n]{0,40})", re.I)


def _case_number(head: str):
    """(parsed number or None, malformed label value or None).

    The first district number in the caption is the case's own; a Supreme
    Court cover may carry several, and is routed elsewhere before this
    matters."""
    m = _CASE_NO.search(head)
    if m:
        cc, yr, tt, seq = m.groups()
        return CaseNumber(m.group(0), int(cc), int(yr), tt.replace(" ", "").upper(), int(seq)), None
    lab = _CASE_LABEL.search(head)
    if lab and lab.group(1).strip():
        return None, lab.group(0).strip()
    return None, None


def _case_type(num: Optional[CaseNumber], low: str, signals) -> CaseType:
    if num:
        ct = CASE_TYPE_CODES.get(num.type_code, CaseType.UNKNOWN)
        signals.append(f"case type from number: {num.type_code}")
        return ct
    # No number: "State of North Dakota, Plaintiff, v. X, Defendant" is how
    # a prosecution is captioned. The State can be a civil plaintiff too, so
    # this is a hint the report labels as such, not a finding.
    if re.search(r"state\s+of\s+north\s+dakota,?\s+plaintiff", low):
        signals.append("case type inferred: State as plaintiff (criminal "
                       "caption form; unconfirmed without a case number)")
        return CaseType.CRIMINAL
    return CaseType.UNKNOWN


# Lines that end the party block; the title follows the last of them.
_PARTY_ROLE = re.compile(
    r"^(?:plaintiffs?|defendants?|petitioners?|respondents?|appellants?|"
    r"appellees?|intervenors?|third[- ]party\s+\w+|garnishees?)"
    r"(?:\s+and\s+\w+)?[.,;]?\s*\)?$", re.I)


def _is_upper(s: str) -> bool:
    letters = [c for c in s if c.isalpha()]
    return len(letters) >= 4 and sum(c.isupper() for c in letters) / len(letters) > 0.8


_CAPTION_FURNITURE = re.compile(
    r"state\s+of\s+north\s+dakota|county\s+of|in\s+(?:the\s+)?district\s+court|"
    r"judicial\s+district|supreme\s+court|case\s+no|file\s+no|^\)+$", re.I)


# The first section heading or numbered paragraph ends the title; without
# line geometry, these are what separate "BRIEF IN SUPPORT ..." from the
# "INTRODUCTION" heading set in the same capitals right below it.
_SECTION_HEADING = re.compile(
    r"^(?:[ivx]+\.\s+|[a-h]\.\s+|\d+\.\s+)?(?:introduction|statement\b|"
    r"(?:law\s+and\s+)?argument|facts|background|issues?\b|grounds|"
    r"conclusion|relief\s+requested|table\s+of|jurisdiction|parties|"
    r"procedural\s+history|standard\s+of\s+review)", re.I)
_PARA_LABEL = re.compile(r"^(?:\[\s*\u00b6?\s*\w+\s*\]|\u00b6\s*\d)")


def _title(lines: list[str]) -> str:
    """The document title: the uppercase line(s) after the party block."""
    start = 0
    for i, ln in enumerate(lines):
        if _PARTY_ROLE.match(ln):
            start = i + 1
    title = []
    for ln in lines[start:]:
        if (_PARA_LABEL.match(ln)
                or (title and _SECTION_HEADING.match(ln))):
            break
        if _is_upper(ln) and not _CAPTION_FURNITURE.search(ln):
            title.append(ln)
        elif title:
            break
    return " ".join(title)


# Two passes. The noun a title opens with decides first ("MOTION FOR SUMMARY
# JUDGMENT" is a motion though it names a judgment; "ORDER GRANTING MOTION"
# is an order; "STIPULATION AND ORDER" a stipulation, caught as combined
# later). Titles that open with something else ("FINDINGS OF FACT ... AND
# ORDER FOR JUDGMENT") fall to the second pass, where order matters: the
# first pattern found anywhere wins.
_DOC_PATTERNS: tuple[tuple[str, DocType], ...] = (
    (r"notice\s+of\s+entry\s+of\s+(?:judgment|order)", DocType.NOTICE_OF_ENTRY),
    (r"notice\s+of\s+(?:motion|hearing)", DocType.NOTICE_OF_MOTION),
    (r"notice\s+of\s+(?:appearance|substitution)", DocType.NOTICE_OF_APPEARANCE),
    (r"(?:certificate|affidavit|declaration|proof)\s+of\s+(?:\w+\s+)?service",
     DocType.CERTIFICATE_OF_SERVICE),
    (r"(?:\w+\s+){0,2}brief\b|memorandum\b", DocType.BRIEF),
    (r"stipulat", DocType.STIPULATION),
    (r"order\b|judgment\b|decree\b", DocType.PROPOSED_ORDER),
    (r"(?:\w+\s+){0,2}motion\b", DocType.MOTION),
    (r"declaration\b|affidavit\b", DocType.DECLARATION),
    (r"complaint\b|petition\b|information\b", DocType.COMPLAINT),
    (r"answer\b", DocType.ANSWER),
    (r"summons\b", DocType.SUMMONS),
    (r"notice\b", DocType.NOTICE),
)
# Words that may precede the operative noun without changing it.
_TITLE_PREFIX = re.compile(
    r"^(?:\[?proposed\]?\s+|amended\s+|supplemental\s+|corrected\s+|"
    r"(?:plaintiffs?|defendants?|petitioners?|respondents?|the\s+state)(?:s)?"
    r"\s+|joint\s+|ex\s+parte\s+)+")


def _doc_type(title: str):
    low = title.lower().replace("'", "").replace("\u2019", "")
    head = _TITLE_PREFIX.sub("", low)
    for anchored in (True, False):
        for pat, dt in _DOC_PATTERNS:
            if (re.match(pat, head) if anchored
                    else re.search(r"\b" + pat, low)):
                kind = _brief_kind(low) if dt is DocType.BRIEF else None
                return dt, kind
    return (DocType.OTHER if title else DocType.UNKNOWN), None


def _brief_kind(low: str) -> BriefKind:
    if re.search(r"\breply\b", low):
        return BriefKind.REPLY
    if re.search(r"\banswer\b|\bopposition\b|\bopposing\b|\bresponse\b|"
                 r"\bresist", low):
        return BriefKind.ANSWER
    return BriefKind.PRINCIPAL
