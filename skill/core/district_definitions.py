"""District-court content checks — pure data, no third-party imports.

The checks that take reading rather than measuring. Claude evaluates them in
the skill session (workflows/district.md) and writes ``<stem>-filing-semantic.json``;
``build_filing_report.py`` reconciles that file against this inventory, so a
check that was supposed to run and did not is reported undetermined, never
passed.

Tuple shape: (check_id, name, ref, doc_types, level, question)
``doc_types`` of None means every document type.
"""

from __future__ import annotations

from core.court_classifier import CaseType, DocType
from core.filing_models import FilingCheck, Level, Status

DISTRICT_SEMANTIC_CHECKS = [
    ("DC-001", "Motion states its grounds",
     "N.D.R.Civ.P. 7(b)(1)(B); N.D.R.Crim.P. 47(b)",
     [DocType.MOTION], Level.RULE,
     "Does the motion state with particularity the grounds for the order it "
     "seeks? A bare reference to a supporting brief, with no grounds in the "
     "motion itself, does not."),
    ("DC-002", "Motion states the relief sought",
     "N.D.R.Civ.P. 7(b)(1)(C); N.D.R.Crim.P. 47(b)",
     [DocType.MOTION], Level.RULE,
     "Does the motion state the relief or order sought?"),
    ("DC-003", "Notice of motion states the hearing or submission",
     "N.D.R.Ct. 3.2(a)(1)",
     [DocType.NOTICE_OF_MOTION], Level.RULE,
     "Does the notice state the time of the hearing and whether it is for "
     "evidence, oral argument, or both, or else that the motion will be "
     "decided on briefs unless a hearing is timely requested?"),
    ("DC-004", "Notice of entry identifies the judgment",
     "App. K(c)(2); N.D.R.Civ.P. 58(b)",
     [DocType.NOTICE_OF_ENTRY], Level.FIX,
     "Does the notice of entry of judgment identify the docket (index) number "
     "of the judgment and the date the judgment was signed?"),
    ("DC-005", "Minors named by initials", "N.D.R.Ct. 3.4(b)(1)(C)",
     None, Level.RULE,
     "Is any individual known to be a minor named by full name rather than "
     "initials? Exempt under 3.4(b)(3)(E): a minor who is a party in a "
     "non-criminal traffic case, a change-of-name case, a minor "
     "conservatorship, or a domestic-violence, disorderly-conduct, or "
     "sexual-assault protection order, or when law or the court requires the "
     "full name."),
    ("DC-006", "North Dakota citations are medium-neutral", "N.D.R.Ct. 11.6",
     [DocType.BRIEF], Level.RULE,
     "Does the initial citation of each North Dakota Supreme Court or Court "
     "of Appeals opinion decided on or after January 1, 1997, give the year, "
     "ND or ND App, and sequential number (with the N.W.2d cite when "
     "available), and does each pre-1997 opinion's initial citation give the "
     "North Western Reporter volume and page?"),
    ("DC-007", "Filed by a party", "N.D.R.Ct. 3.1(c)(2), (h)(1)",
     None, Level.MAY,
     "Does the signature block show that the filer is a party or a party's "
     "attorney? Since September 1, 2026, a non-party may not file unless a "
     "rule, law, or the court allows it (an amicus with leave, a garnishee, "
     "an intervenor), and Rule 3.1(h)(1) says non-conforming documents may "
     "not be filed."),
]

DISTRICT_SEMANTIC_IDS = [c[0] for c in DISTRICT_SEMANTIC_CHECKS]


def applicable_semantic_checks(doc_type: DocType, case_type: CaseType):
    """The semantic checks that apply to this document.

    UNKNOWN document type: every check. The reviewer reads the document and
    answers each one that fits what it turns out to be, leaving the rest not
    determined; none is silently skipped, because the reason a type is
    unknown is usually a caption defect the filer must fix anyway.
    """
    out = []
    for cid, name, ref, types, level, question in DISTRICT_SEMANTIC_CHECKS:
        if types is None or doc_type in types or doc_type is DocType.UNKNOWN:
            out.append((cid, name, ref, level, question))
    return out


def semantic_result(item: dict, definition) -> FilingCheck:
    """Build a FilingCheck from one entry of the semantic JSON.

    ``item`` is ``{"check_id", "passed": true|false|null, "message", "pages"}``;
    ``passed: null`` (or an absent item) means not determined.
    """
    cid, name, ref, level, _ = definition
    passed = item.get("passed") if item else None
    status = (Status.UNDETERMINED if passed is None
              else Status.PASS if passed else Status.FAIL)
    message = (item or {}).get("message") or (
        "Not evaluated in the review; check by hand." if passed is None else "")
    return FilingCheck(cid, name, ref, status, level, message,
                       pages=list((item or {}).get("pages") or []))


# ---------------------------------------------------------------------------
# Page-image reading of scanned pages
# ---------------------------------------------------------------------------
# On a scan the text layer is missing (an image) or unreliable (OCR), and the
# structure checks report "check by hand". With the user's consent — reading
# page images uses more of their usage — Claude reads the rendered pages and
# answers these questions instead. A visual answer only ever replaces a
# structure check that is undetermined or absent; a result measured from a
# real text layer is never overridden.
#
# Shape: check_id -> (name, ref, level when it fails, question)
VISUAL_CHECKS = {
    "DS-001": ("Caption identifies the court and document", "N.D.R.Civ.P. 10(a)",
               Level.FIX,
               "Does the first page carry a district-court caption: State of "
               "North Dakota, In District Court, the county, the parties, and a "
               "title naming the document?"),
    "DS-003": ("Case number on the document", "N.D.R.Ct. 3.1(e); App. K(c)(5)",
               Level.FIX,
               "Does the first page show the district case number? Give it "
               "exactly as printed in \"case_number\", and say in "
               "\"upper_right\" (true/false) whether it sits in the upper "
               "right of the page. A complaint or petition that opens the "
               "case may have none: then answer true and say so."),
    "DS-009": ("Paragraphs numbered", "N.D.R.Ct. 3.5(b)(2); App. K(c)(11)",
               Level.MAY,
               "Are the body paragraphs numbered with arabic numerals ([1], "
               "¶ 1, or 1.), in sequence? The caption, headings, block "
               "quotations, lists, and the signature block are not body "
               "paragraphs; a single paragraph on a single page is exempt. "
               "Read [¶3] for what OCR shows as [73]."),
    "DS-010": ("Signature block complete", "N.D.R.Ct. 3.1(b); App. K(c)(3), (c)(8)",
               Level.MAY,
               "Is the document signed (a handwritten signature, \"/s/ Name\", or "
               "an electronic signature), and does the block give the signer's "
               "address and telephone number — and for an attorney, also a "
               "service e-mail address and Board of Law Examiners ID number? A "
               "proposed order or judgment is signed by the judge: answer true "
               "and say so."),
}
VISUAL_IDS = list(VISUAL_CHECKS)


def visual_result(item: dict, check_id: str) -> FilingCheck:
    """A structure check answered from the page image. ``passed: null`` stays
    undetermined; the message says the answer came from the image."""
    name, ref, level, _ = VISUAL_CHECKS[check_id]
    passed = item.get("passed")
    status = (Status.UNDETERMINED if passed is None
              else Status.PASS if passed else Status.FAIL)
    text = (item.get("message") or "").strip()
    message = "Read from the page image" + (f": {text}" if text else ".")
    return FilingCheck(check_id, name, ref, status, level, message,
                       pages=list(item.get("pages") or []))
