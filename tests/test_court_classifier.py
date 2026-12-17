"""Tests for court / case / document-type identification from the caption."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "skill"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core.court_classifier import (  # noqa: E402
    COUNTIES,
    COUNTY_CODES,
    BriefKind,
    CaseType,
    Court,
    DocType,
    identify_filing,
)


def district(title, *, county="COUNTY OF CASS", number="Case No. 09-2099-CV-00101",
             parties=("Jordan Avery,", "Plaintiff,", "v.",
                      "Prairie Grain Cooperative,", "Defendant."),
             body="[¶1] The Plaintiff moves the Court."):
    return "\n".join(["STATE OF NORTH DAKOTA", "IN DISTRICT COURT", county,
                      "EAST CENTRAL JUDICIAL DISTRICT", number, *parties,
                      title, body])


# ---------------------------------------------------------------------------
# County table
# ---------------------------------------------------------------------------

def test_county_table_is_complete_and_alphabetical():
    assert len(COUNTIES) == 53
    assert list(COUNTIES) == sorted(COUNTIES, key=lambda c: c.lower())


@pytest.mark.parametrize("county,code", [
    # Every prefix observed in case numbers cited in ND opinions.
    ("Burleigh", 8), ("Cass", 9), ("Dunn", 13), ("Grand Forks", 18),
    ("Hettinger", 21), ("McKenzie", 27), ("Morton", 30), ("Stutsman", 47),
    ("Ward", 51), ("Wells", 52), ("Adams", 1), ("Williams", 53),
])
def test_county_codes(county, code):
    assert COUNTY_CODES[county] == code


# ---------------------------------------------------------------------------
# Court
# ---------------------------------------------------------------------------

def test_supreme_cover_naming_the_district_court_is_supreme():
    text = "\n".join([
        "IN THE SUPREME COURT", "STATE OF NORTH DAKOTA",
        "Supreme Court No. 20990004", "Cass County No. 09-2099-CV-00101",
        "Jordan Avery,", "Plaintiff and Appellee,", "v.",
        "Prairie Grain Cooperative,", "Defendant and Appellant.",
        "Appeal from the District Court of Cass County",
        "East Central Judicial District", "BRIEF OF APPELLANT"])
    assert identify_filing(text).court is Court.SUPREME


@pytest.mark.parametrize("heading", [
    "IN THE SUPREME COURT OF NORTH DAKOTA",
    "IN THE SUPREME COURT\nSTATE OF NORTH DAKOTA",
    "Supreme Court File No. 20990004",
])
def test_supreme_heading_forms(heading):
    assert identify_filing(heading + "\nAPPELLANT'S BRIEF").court is Court.SUPREME


def test_district_brief_quoting_the_supreme_court_stays_district():
    text = district("BRIEF IN SUPPORT OF MOTION",
                    body="Supreme Court precedent controls this motion.")
    assert identify_filing(text).court is Court.DISTRICT


def test_county_first_form():
    text = district("MOTION TO COMPEL", county="BURLEIGH COUNTY",
                    number="Case No. 08-2099-CV-00007")
    ident = identify_filing(text)
    assert (ident.court, ident.county) == (Court.DISTRICT, "Burleigh")
    assert ident.county_code_matches is True


def test_multiword_and_mixed_case_counties():
    for name in ("Grand Forks", "Golden Valley", "McKenzie", "LaMoure"):
        ident = identify_filing(district("MOTION", county=f"COUNTY OF {name.upper()}"))
        assert ident.county == name


def test_no_caption_is_unknown():
    ident = identify_filing("MEMORANDUM\nThe parties met on Tuesday.")
    assert ident.court is Court.UNKNOWN


# ---------------------------------------------------------------------------
# Case number and case type
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("raw,canon", [
    ("09-2099-CV-00101", "09-2099-CV-00101"),
    ("9-2099-CV-101", "09-2099-CV-00101"),   # App. K(c)(5): no leading zeroes
])
def test_case_number_canonical(raw, canon):
    ident = identify_filing(district("MOTION", number=f"Case No. {raw}"))
    assert ident.case_number.canonical == canon


@pytest.mark.parametrize("code,ct", [
    ("CV", CaseType.CIVIL), ("CR", CaseType.CRIMINAL), ("DM", CaseType.CIVIL),
    ("PR", CaseType.CIVIL), ("MH", CaseType.CIVIL), ("JV", CaseType.JUVENILE),
    ("ZZ", CaseType.UNKNOWN),
])
def test_case_type_from_code(code, ct):
    ident = identify_filing(district("MOTION",
                                     number=f"Case No. 09-2099-{code}-00001"))
    assert ident.case_type is ct


def test_county_mismatch_is_reported_not_corrected():
    ident = identify_filing(district("MOTION", number="Case No. 08-2099-CV-00101"))
    assert ident.county == "Cass" and ident.county_code_matches is False


def test_malformed_number_is_kept_for_the_message():
    ident = identify_filing(district("MOTION", number="Civ. No. 101"))
    assert ident.case_number is None
    assert "101" in ident.case_number_malformed


def test_state_as_plaintiff_without_number_hints_criminal():
    text = district("MOTION TO SUPPRESS", number="",
                    parties=("State of North Dakota,", "Plaintiff,", "v.",
                             "Casey Lindqvist,", "Defendant."))
    ident = identify_filing(text)
    assert ident.case_type is CaseType.CRIMINAL
    assert any("unconfirmed" in s for s in ident.signals)


# ---------------------------------------------------------------------------
# Document type
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("title,dt", [
    ("MOTION FOR SUMMARY JUDGMENT", DocType.MOTION),
    ("DEFENDANT'S MOTION TO DISMISS", DocType.MOTION),
    ("PLAINTIFF’S MOTION TO COMPEL", DocType.MOTION),
    ("NOTICE OF MOTION", DocType.NOTICE_OF_MOTION),
    ("NOTICE OF HEARING", DocType.NOTICE_OF_MOTION),
    ("NOTICE OF ENTRY OF JUDGMENT", DocType.NOTICE_OF_ENTRY),
    ("NOTICE OF APPEARANCE", DocType.NOTICE_OF_APPEARANCE),
    ("BRIEF IN SUPPORT OF MOTION FOR SUMMARY JUDGMENT", DocType.BRIEF),
    ("MEMORANDUM IN SUPPORT OF MOTION TO DISMISS", DocType.BRIEF),
    ("[PROPOSED] ORDER GRANTING MOTION TO DISMISS", DocType.PROPOSED_ORDER),
    ("ORDER GRANTING SUMMARY JUDGMENT", DocType.PROPOSED_ORDER),
    ("FINDINGS OF FACT, CONCLUSIONS OF LAW, AND ORDER FOR JUDGMENT",
     DocType.PROPOSED_ORDER),
    ("STIPULATION AND ORDER", DocType.STIPULATION),
    ("CERTIFICATE OF SERVICE", DocType.CERTIFICATE_OF_SERVICE),
    ("AFFIDAVIT OF SERVICE BY ELECTRONIC MEANS", DocType.CERTIFICATE_OF_SERVICE),
    ("DECLARATION OF JORDAN AVERY", DocType.DECLARATION),
    ("AFFIDAVIT OF JORDAN AVERY", DocType.DECLARATION),
    ("COMPLAINT", DocType.COMPLAINT),
    ("ANSWER", DocType.ANSWER),
    ("ANSWER AND COUNTERCLAIM", DocType.ANSWER),
    ("SUMMONS", DocType.SUMMONS),
])
def test_doc_type(title, dt):
    assert identify_filing(district(title)).doc_type is dt


@pytest.mark.parametrize("title,kind,r56", [
    ("BRIEF IN SUPPORT OF MOTION FOR SUMMARY JUDGMENT", BriefKind.PRINCIPAL, True),
    ("ANSWER BRIEF IN OPPOSITION TO MOTION FOR SUMMARY JUDGMENT",
     BriefKind.ANSWER, True),
    ("BRIEF IN RESPONSE TO MOTION FOR SUMMARY JUDGMENT", BriefKind.ANSWER, True),
    ("REPLY BRIEF IN SUPPORT OF MOTION FOR SUMMARY JUDGMENT",
     BriefKind.REPLY, True),
    ("BRIEF IN SUPPORT OF MOTION TO COMPEL DISCOVERY", BriefKind.PRINCIPAL, False),
])
def test_brief_kind_and_rule56(title, kind, r56):
    ident = identify_filing(district(title))
    assert (ident.doc_type, ident.brief_kind, ident.rule56) == (
        DocType.BRIEF, kind, r56)


def test_title_stops_at_section_heading():
    text = district("BRIEF IN SUPPORT OF MOTION FOR SUMMARY JUDGMENT",
                    body="INTRODUCTION\n[¶1] Avery stored wheat.")
    assert identify_filing(text).title == (
        "BRIEF IN SUPPORT OF MOTION FOR SUMMARY JUDGMENT")


def test_multiline_title_is_joined():
    text = district("REPLY BRIEF IN SUPPORT OF\nMOTION FOR SUMMARY JUDGMENT")
    ident = identify_filing(text)
    assert ident.title == "REPLY BRIEF IN SUPPORT OF MOTION FOR SUMMARY JUDGMENT"
    assert ident.rule56


def test_cover_letter_is_a_letter_not_the_motion_it_encloses():
    text = "\n".join(["Ellis Law Office", "Clerk of District Court",
                      "Cass County Courthouse",
                      "Re: Avery v. Prairie Grain, Case No. 09-2099-CV-00101",
                      "Dear Clerk:", "Enclosed for filing please find the "
                      "Plaintiff's Motion for Summary Judgment."])
    assert identify_filing(text).doc_type is DocType.LETTER


# ---------------------------------------------------------------------------
# Against the synthetic fixtures and the filed Supreme Court briefs
# ---------------------------------------------------------------------------

fitz = pytest.importorskip("fitz", reason="PyMuPDF required for PDF fixtures")
import district_fixtures as dfx  # noqa: E402

# Image-only scans have no text to classify; that is their own finding.
_SKIP_GROUPS = {"file", "security"}
_CHEAP = [f for f in dfx.FIXTURES
          if f.group not in _SKIP_GROUPS and not f.name.startswith("scan_")
          and not f.name.endswith(("_pages",))]


@pytest.mark.parametrize("fx", _CHEAP, ids=lambda f: f.name)
def test_fixture_identity(fx):
    doc = fx.build()
    if doc is None:
        pytest.skip("prerequisite unavailable")
    ident = identify_filing(doc[0].get_text())
    assert ident.court.value == fx.court
    if fx.doc_type not in ("combined", "unknown"):
        assert ident.doc_type.value == fx.doc_type
    if fx.court == "district" and fx.doc_type != "letter":
        assert ident.case_type.value in (fx.case_type, "unknown")


def test_image_only_scan_is_undetermined():
    fx = next(f for f in dfx.FIXTURES if f.name == "scan_300dpi")
    ident = identify_filing(fx.build()[0].get_text())
    assert ident.court is Court.UNKNOWN and ident.doc_type is DocType.UNKNOWN


_REAL = sorted(p for p in (PROJECT_DIR / "test-data").glob("*.pdf")
               if not p.name.startswith(("compliance-", "hidden-text")))


@pytest.mark.skipif(not _REAL, reason="test-data/ briefs not present")
@pytest.mark.parametrize("pdf", _REAL, ids=lambda p: p.name[:40])
def test_filed_supreme_court_briefs_route_to_supreme(pdf):
    """Every filed brief in test-data/ is a Supreme Court brief, and 21 of
    them name a district court and carry a district case number."""
    assert identify_filing(fitz.open(pdf)[0].get_text()).court is Court.SUPREME
