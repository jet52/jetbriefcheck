"""Structural checks for district-court e-filing: caption, case number,
paragraph numbering, signature block, one document per file."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "skill"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

fitz = pytest.importorskip("fitz", reason="PyMuPDF required")

import district_fixtures as dfx  # noqa: E402
from core import checks_structure as cs  # noqa: E402
from core.court_classifier import COUNTIES  # noqa: E402
from core.filing_models import Status  # noqa: E402

STRUCTURE_GROUPS = {"caption", "paragraphs", "signature", "combined"}

EXPECTED = {
    "caption_missing_case_number": {"DS-003": "fix"},
    "caption_case_number_upper_left": {"DS-006": "may"},
    "caption_county_code_mismatch": {"DS-004": "fix"},
    "caption_leading_zeros_omitted": {},
    "caption_missing_county": {"DS-002": "fix"},
    "caption_wrong_judicial_district": {"DS-005": "may"},
    "caption_malformed_case_number": {"DS-003": "fix"},
    "para_none": {"DS-009": "may"},
    "para_bracket_plain": {},
    "para_pilcrow_space": {},
    "para_arabic_period": {},
    "para_roman": {"DS-009": "may"},
    "para_gap": {"DS-009": "may"},
    "para_duplicate": {"DS-009": "may"},
    "para_starts_at_two": {"DS-009": "may"},
    "para_partial": {"DS-009": "may"},
    "para_indented_numbers": {"DS-009": "info"},
    "para_numbered_heading": {"DS-009": "info"},
    "para_single_paragraph_exempt": {},
    "para_bulleted_list_unnumbered": {},
    "sig_missing_bar_id": {"DS-010": "may"},
    "sig_missing_email": {"DS-010": "may"},
    "sig_missing_phone": {"DS-010": "may"},
    "sig_missing_address": {"DS-010": "may"},
    "sig_blank_line": {"DS-010": "may"},
    "sig_drawn_signature": {},
    "sig_self_represented_complete": {},
    "sig_self_represented_no_phone": {"DS-010": "may"},
    "sig_second_attorney_incomplete": {},
    "combo_motion_and_notice": {"DS-008": "fix"},
    "combo_motion_and_service": {"DS-008": "fix"},
    "combo_stipulation_and_order": {"DS-008": "fix"},
    "combo_brief_with_exhibit": {"DS-008": "fix"},
    "combo_declaration_with_exhibit": {"DS-008": "fix"},
    "combo_cover_letter_then_motion": {"DS-007": "fix", "DS-008": "fix"},
    "combo_cover_letter_alone": {"DS-007": "fix"},
    "combo_brief_mentions_exhibit": {},
}

# Fixtures outside the structure groups whose defects legitimately show up
# here too: a missing or swapped page takes paragraphs with it; an
# unindented single-spaced quotation reads as an unnumbered paragraph.
SIDE_EFFECTS = {
    "page_out_of_order": {"DS-009": "may"},
    "page_missing": {"DS-009": "may"},
    "r56_single_spaced_quote_not_indented": {"DS-009": "info"},
}
IMAGE_ONLY = {"scan_150dpi", "scan_200dpi", "scan_300dpi"}


def _got(path):
    return {c.check_id: ("undet" if c.status is Status.UNDETERMINED
                         else c.level.value)
            for c in cs.run_structure_checks(path)
            if c.status is not Status.PASS}


@pytest.fixture(scope="module")
def outdir(district_fixtures_dir):
    return district_fixtures_dir


def test_every_structure_fixture_has_an_expectation():
    assert {f.name for f in dfx.FIXTURES if f.group in STRUCTURE_GROUPS} \
        == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_structure_fixture(outdir, name):
    out, _ = outdir
    assert _got(out / f"{name}.pdf") == EXPECTED[name]


_OTHERS = sorted(f.name for f in dfx.FIXTURES
                 if f.court == "district" and f.group not in STRUCTURE_GROUPS
                 | {"file", "security"})


@pytest.mark.parametrize("name", _OTHERS)
def test_no_structural_alarm_on_other_fixtures(outdir, name):
    out, manifest = outdir
    if "skipped" in manifest[name]:
        pytest.skip(manifest[name]["skipped"])
    got = _got(out / f"{name}.pdf")
    if name in IMAGE_ONLY:
        assert got == {"DS-001": "undet"}
    else:
        assert got == SIDE_EFFECTS.get(name, {})


def test_messages_are_actionable(outdir):
    out, _ = outdir
    checks = {c.check_id: c for c in
              cs.run_structure_checks(out / "caption_county_code_mismatch.pdf")}
    assert "Cass County" in checks["DS-004"].message
    assert "Burleigh" in checks["DS-004"].message
    checks = {c.check_id: c for c in
              cs.run_structure_checks(out / "combo_motion_and_service.pdf")}
    assert "certificate of service" in checks["DS-008"].message.lower()
    assert checks["DS-008"].pages == [2]
    checks = {c.check_id: c for c in
              cs.run_structure_checks(out / "sig_missing_bar_id.pdf")}
    assert "Board of Law Examiners ID" in checks["DS-010"].message


# ---------------------------------------------------------------------------
# Tables and patterns
# ---------------------------------------------------------------------------

def test_admin_rule_6_covers_every_county_once():
    listed = [c for cs_ in cs.JUDICIAL_DISTRICTS.values() for c in cs_]
    assert len(listed) == 53 and set(listed) == set(COUNTIES)
    assert len(cs.JUDICIAL_DISTRICTS) == 8


@pytest.mark.parametrize("s", ["(ND ID #09999)", "ND Bar No. 05555",
                               "BLE ID 04321", "N.D. ID No. 07777",
                               "License No. 06666", "ND #05123"])
def test_bar_id_forms(s):
    assert cs._BAR_ID.search(s)


@pytest.mark.parametrize("s", ["(701) 555-0142", "701-555-0142",
                               "701.555.0142", "701 555 0142"])
def test_phone_forms(s):
    assert cs._PHONE.search(s)


@pytest.mark.parametrize("s", ["100 Example Avenue", "PO Box 1234",
                               "P.O. Box 77", "Fargo, ND 58102",
                               "Bismarck, North Dakota 58501", "Suite 300"])
def test_address_forms(s):
    assert cs._STREET.search(s) or cs._CITY_ZIP.search(s)


@pytest.mark.parametrize("text,starts", [
    ("Dated October 1, 2026.", True),
    ("DATED this 1st day of October, 2026.", True),
    ("Respectfully submitted,", True),
    ("dated March 3, 2024. The agreement required the Cooperative to keep",
     False),
    ("Dated as of the closing, the parties exchanged several drafts of the "
     "agreement that the Cooperative later disputed.", False),
])
def test_signature_date_line_is_capitalized_and_short(text, starts):
    ln = cs.Line(1, 72, 400, 500, text, 612, 792)
    assert cs._is_sig_start(ln) is starts


def test_word_that_would_have_fit_marks_a_paragraph_end():
    prev = cs.Line(1, 72, 400, 100, "x" * 60, 612, 792)
    short = cs.Line(1, 72, 300, 124, "Next paragraph begins here", 612, 792)
    long_word = cs.Line(1, 72, 300, 124, "Cooperativeness-indemnification "
                        "follows", 612, 792)
    assert cs._ended_early(prev, short, right=540)
    assert not cs._ended_early(prev, long_word, right=470)


# --- Calibration on accepted record items (Dec. 2026) -----------------------
# Every accepted filing in a 25-item sample drew a false "likely rejected",
# mostly from OCR'd record copies: caption fragments counted as unnumbered
# paragraphs, misread paragraph brackets, a bar number written "(#01234)",
# and a prosecutor read as self-represented. These pin the fixes.

@pytest.mark.parametrize("text,num", [
    ("[1] The Court", 1), ("[(2] It is ordered", 2), ("[{]2] The reason", 2),
    ("—-— -{2]. ND R", 2), ("[¶4] More", 4), ("1. Text", 1)])
def test_paragraph_labels_tolerate_ocr_brackets(text, num):
    assert cs._label(text)[1] == num


def test_a_list_item_is_not_a_paragraph_number():
    assert cs._label("(2) the second ground") is None


def _ln(text, page=1, y=100.0):
    return cs.Line(page, 72, 300, y, text, 612, 792)


def test_body_starts_after_the_caption_when_the_title_is_not_found():
    from core.court_classifier import FilingIdentity
    lines = [_ln("STATE OF NORTH DAKOTA", y=60), _ln("Example Landowners", y=80),
             _ln("Association,", y=90), _ln("Plaintiffs,", y=100), _ln("v.", y=110),
             _ln("State of North Dakota,", y=120), _ln("Defendants.", y=130),
             _ln("Case No. 09-2099-cv-00123", y=140), _ln("The movant asks", y=200)]
    assert cs._body_start(lines, FilingIdentity()) == 8
    lines.insert(8, _ln("[1] Movant moves", y=190))
    assert cs._body_start(lines, FilingIdentity()) == 8


@pytest.mark.parametrize("raw,canonical", [
    ("Case No. 09-2099-cv-00123", "09-2099-CV-00123"),
    ("CASE NO._18-2099-CV-00359", "18-2099-CV-00359"),
    ("Case No. 08 - 2099 - CV - 02101", "08-2099-CV-02101")])
def test_case_number_forms_seen_on_accepted_filings(raw, canonical):
    from core.court_classifier import _case_number
    num, malformed = _case_number(raw)
    assert malformed is None and num.canonical == canonical


def test_parenthesized_bar_number_counts_as_a_bar_id():
    assert cs._BAR_ID.search("BY: Jane Q. Lawyer (#01234)")
    assert not cs._BAR_ID.search("Telephone: 701.237.6983")


def test_prosecutor_block_is_an_attorney_not_self_represented():
    block = "Dated this 14th day of July, 2020.\nState's Attorney's Office"
    assert not cs._SELF_REP.search(block) and cs._ATTORNEY.search(block)


def test_case_number_past_the_caption_window_is_still_found():
    """OCR can put each caption word on its own line, pushing the case number
    past the 40-line caption window; it is still on the front page."""
    from core.court_classifier import identify_filing
    text = ("STATE OF NORTH DAKOTA\nCOUNTY OF CASS\nIN DISTRICT COURT\n"
            + "\n".join(["word"] * 45)
            + "\nCase No. 09-2099-cv-00123\nMOTION FOR SUMMARY JUDGMENT\n")
    assert identify_filing(text).case_number.canonical == "09-2099-CV-00123"


def test_ocr_split_type_code_still_reads_as_a_case_number():
    from core.court_classifier import _case_number
    num, malformed = _case_number("File No. 41-2099-C V-00042")
    assert malformed is None and num.canonical == "41-2099-CV-00042"


def test_complaint_without_a_number_is_not_a_likely_rejection():
    from core.court_classifier import DocType, FilingIdentity
    from core.filing_models import Level
    c = cs._check_case_number(FilingIdentity(doc_type=DocType.COMPLAINT))
    assert c.level is Level.INFO


def test_county_code_mismatch_on_a_scan_is_check_by_hand():
    from core.court_classifier import FilingIdentity, _case_number
    ident = FilingIdentity(county="Adams",
                           case_number=_case_number("91-2099-CV-00013")[0])
    assert cs._check_county_code(ident).status is Status.FAIL
    assert cs._check_county_code(ident, scanned=True).status is Status.UNDETERMINED
