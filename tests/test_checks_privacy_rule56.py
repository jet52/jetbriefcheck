"""Privacy (N.D.R.Ct. 3.4) and Rule 56 brief checks for district filings."""

from __future__ import annotations

import functools
import hashlib
import sys
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "skill"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

fitz = pytest.importorskip("fitz", reason="PyMuPDF required")

import district_fixtures as dfx  # noqa: E402
from core import checks_privacy as cp  # noqa: E402
from core.checks_rule56 import run_rule56_checks  # noqa: E402
from core.court_classifier import DocType, identify_filing  # noqa: E402
from core.filing_models import Status  # noqa: E402


def _summ(checks):
    return {c.check_id: ("undet" if c.status is Status.UNDETERMINED
                         else c.level.value)
            for c in checks if c.status is not Status.PASS}


@pytest.fixture(scope="module")
def outdir(district_fixtures_dir):
    return district_fixtures_dir


# ---------------------------------------------------------------------------
# Privacy
# ---------------------------------------------------------------------------

PRIVACY_EXPECTED = {
    "privacy_full_ssn": {"DP-001": "rule"},
    "privacy_ssn_last_four": {"DP-004": "info"},
    "privacy_full_birthdate": {"DP-002": "rule"},
    "privacy_account_number": {"DP-003": "rule"},
    "image_redaction_bars": {"DP-004": "info"},
}


@pytest.mark.parametrize("name", sorted(f.name for f in dfx.FIXTURES
                                        if f.court == "district"
                                        and f.group not in ("file", "security")))
def test_privacy_on_every_fixture(outdir, name):
    out, manifest = outdir
    if "skipped" in manifest[name]:
        pytest.skip(manifest[name]["skipped"])
    got = _summ(cp.run_privacy_checks(out / f"{name}.pdf"))
    assert got == PRIVACY_EXPECTED.get(name, {})


def test_findings_are_masked(outdir):
    out, _ = outdir
    for name, secret in (("privacy_full_ssn", "900-12-3456"),
                         ("privacy_account_number", "4400123498765521")):
        msgs = " ".join(c.message for c in
                        cp.run_privacy_checks(out / f"{name}.pdf"))
        assert secret not in msgs
        assert secret[-4:] in msgs


@pytest.mark.parametrize("text,n", [
    ("SSN 900-12-3456", 1),
    ("Social Security No.: 900123456", 1),
    ("EIN 12-3456789", 1),
    ("call (701) 555-0142 or 701-555-0142", 0),
    ("Case No. 09-2099-CV-00101", 0),
    ("XXX-XX-3456", 0),
])
def test_ssn_tin_patterns(text, n):
    assert len(cp.find_ssn_tin(text)) == n


@pytest.mark.parametrize("text,n", [
    ("She was born on February 14, 1990.", 1),
    ("DOB: 02/14/1990", 1),
    ("date of birth 1990-02-14", 1),
    ("born in 1990", 0),                         # year only: allowed
    ("The order was entered February 14, 2026.", 0),
])
def test_birth_date_patterns(text, n):
    assert len(cp.find_birth_dates(text)) == n


@pytest.mark.parametrize("text,n", [
    ("account number 4400123498765521", 1),
    ("Acct. 1234 5678 9012", 1),
    ("card 4111 1111 1111 1111", 1),             # Luhn-valid without keyword too
    ("4111111111111111", 1),
    ("account ending in 5521", 0),
    ("judgment of $64,890 entered 2026", 0),
    ("ND ID #09999, (701) 555-0142, 58102", 0),
])
def test_account_patterns(text, n):
    assert len(cp.find_account_numbers(text)) == n


def test_criminal_birth_date_is_info_not_rule(tmp_path):
    w = dfx.Writer()
    dfx.caption(w, "MOTION FOR RELEASE", dfx.CRIMINAL)
    w.para("The defendant was born on February 14, 1990.")
    dfx.signature(w, party="Defendant")
    path = tmp_path / "crim_dob.pdf"
    w.finish().save(path)
    assert _summ(cp.run_privacy_checks(path)) == {"DP-002": "info"}


# ---------------------------------------------------------------------------
# Rule 56
# ---------------------------------------------------------------------------

RULE56_EXPECTED = {
    "r56_principal_38_pages": {},
    "r56_principal_39_pages": {"DB-001": "rule"},
    "r56_reply_12_pages": {},
    "r56_reply_13_pages": {"DB-001": "rule"},
    "r56_answer_38_pages": {},
    "r56_font_11_5": {"DB-002": "rule"},
    "r56_font_12": {},
    "r56_cpi_17": {"DB-003": "rule"},
    "r56_cpi_15_5": {},
    "r56_single_spaced": {"DB-004": "rule"},
    "r56_single_spaced_quote": {},
    "r56_single_spaced_quote_not_indented": {"DB-004": "rule"},
}


@pytest.mark.parametrize("name", sorted(RULE56_EXPECTED))
def test_rule56_fixture(outdir, name):
    out, _ = outdir
    checks = run_rule56_checks(out / f"{name}.pdf")
    assert [c.check_id for c in checks] == ["DB-001", "DB-002", "DB-003", "DB-004"]
    assert _summ(checks) == RULE56_EXPECTED[name]


@pytest.mark.parametrize("name", ["nonr56_brief_45_pages",
                                  "nonr56_brief_single_spaced",
                                  "base_civil_motion", "base_criminal_brief"])
def test_rule56_does_not_apply_outside_summary_judgment(outdir, name):
    out, _ = outdir
    assert run_rule56_checks(out / f"{name}.pdf") == []


def test_horizontally_compressed_type_is_still_12_point(outdir):
    """MuPDF reports 85%-scaled 12-point type as 11.06; its height is 12."""
    out, _ = outdir
    msg = next(c for c in run_rule56_checks(out / "r56_cpi_17.pdf")
               if c.check_id == "DB-002").message
    assert "12 point" in msg


# Filed briefs measured as if they were Rule 56 briefs: real typography.
_REAL = sorted(p for p in (PROJECT_DIR / "test-data").glob("*.pdf")
               if not p.name.startswith(("compliance-", "hidden-text")))


@functools.lru_cache(maxsize=None)
def _as_rule56(pdf):
    ident = identify_filing(fitz.open(pdf)[0].get_text())
    ident.doc_type, ident.rule56 = DocType.BRIEF, True
    return _summ(c for c in run_rule56_checks(pdf, ident)
                 if c.check_id != "DB-001")


# Real findings, each confirmed by reading the brief. The filed briefs are
# keyed by a digest of their bytes, not by name: this file is public and the
# briefs are not ours to name. Findings: two briefs (three files) set long
# stretches in 11-point type and single-space an unindented quotation; one
# original brief is single-spaced while its court-ordered correction (absent
# here, so it must pass) is not; one pro se brief is single-spaced with
# 11-point passages; three are OCR'd scans, undeterminable.
_REAL_FINDINGS = {
    "14209b86aa9482fa": {"DB-002": "rule", "DB-004": "rule"},
    "51879a267aa003d2": {"DB-002": "rule", "DB-004": "rule"},
    "e8ac0a19108d5568": {"DB-002": "rule", "DB-004": "rule"},
    "9a84f184123e6d47": {"DB-004": "rule"},
    "fb05fd872c700ac9": {"DB-002": "rule", "DB-004": "rule"},
    "6c666d1040755d89": {"DB-002": "undet", "DB-003": "undet", "DB-004": "undet"},
    "e4a3d00f28b589ef": {"DB-002": "undet", "DB-003": "undet", "DB-004": "undet"},
    "6ae36884e2171195": {"DB-002": "undet", "DB-003": "undet", "DB-004": "undet"},
}


def _digest(pdf: Path) -> str:
    return hashlib.sha256(pdf.read_bytes()).hexdigest()[:16]


@pytest.mark.skipif(not _REAL, reason="test-data/ briefs absent")
@pytest.mark.parametrize("pdf", _REAL, ids=lambda p: p.name[:40])
def test_real_typography(pdf):
    want = _REAL_FINDINGS.get(_digest(pdf), {})
    assert _as_rule56(pdf) == want
