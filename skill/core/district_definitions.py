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
