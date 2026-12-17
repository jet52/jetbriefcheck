"""Rendering checks for district-court e-filing, against the synthetic
boundary fixtures and, as a false-alarm guard, the filed briefs in test-data/.
"""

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
from core.checks_rendering import run_rendering_checks  # noqa: E402
from core.filing_models import Level, Status, Verdict, verdict  # noqa: E402

RENDERING_GROUPS = {"color", "image", "page", "security", "file"}

# What each rendering fixture must produce: {check_id: level or "undet"}.
# Every other rendering check must pass.
EXPECTED = {
    "color_red_heading": {"DR-005": "fix"},
    "color_body_text_blue": {"DR-005": "fix"},
    "color_hyperlink": {"DR-006": "may", "DR-010": "may"},
    "color_plain_url_text": {},
    "color_highlight_annotation": {"DR-005": "fix"},
    "color_highlight_baked": {"DR-005": "fix"},
    "color_photo": {"DR-005": "fix"},
    "color_small_logo": {"DR-006": "may"},
    "color_grayscale_photo": {},
    "color_rgb_neutral_scan": {},
    "color_rgb_faint_tint": {"DR-006": "may"},
    "image_black_block": {"DR-007": "fix"},
    "image_redaction_bars": {},
    "scan_150dpi": {"DR-008": "fix", "DR-009": "undet"},
    "scan_200dpi": {"DR-008": "may", "DR-009": "undet"},
    "scan_300dpi": {"DR-009": "undet"},
    "scan_300dpi_ocr": {"DR-013": "info"},
    "page_landscape_insert": {"DR-004": "may"},
    "page_legal_size": {"DR-003": "fix"},
    "page_a4": {"DR-003": "may"},
    "page_out_of_order": {"DR-011": "fix"},
    "page_first_page_unnumbered": {},
    "page_missing": {"DR-011": "fix"},
    "security_user_password": {"DR-002": "fix"},
    "security_owner_restrictions": {"DR-002": "fix"},
    "file_zero_bytes": {"DR-001": "fix"},
    "file_truncated": {"DR-001": "fix"},
    "font_embedded_cid": {"DR-012": "info"},
}


@pytest.fixture(scope="module")
def outdir(district_fixtures_dir):
    return district_fixtures_dir


def _results(outdir, name):
    out, manifest = outdir
    if "skipped" in manifest[name]:
        pytest.skip(manifest[name]["skipped"])
    checks = run_rendering_checks(out / f"{name}.pdf")
    return {c.check_id: ("undet" if c.status is Status.UNDETERMINED
                         else c.level.value)
            for c in checks if c.status is not Status.PASS}, checks


def test_every_rendering_fixture_has_an_expectation():
    names = {f.name for f in dfx.FIXTURES if f.group in RENDERING_GROUPS}
    assert names == set(EXPECTED)


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_rendering_fixture(outdir, name):
    got, _ = _results(outdir, name)
    assert got == EXPECTED[name]


@pytest.mark.parametrize("name", [f.name for f in dfx.FIXTURES
                                  if f.group == "baseline"])
def test_baselines_pass_every_rendering_check(outdir, name):
    got, checks = _results(outdir, name)
    assert got == {}
    assert verdict(checks) is Verdict.READY


def test_verdict_follows_the_worst_finding(outdir):
    _, checks = _results(outdir, "page_legal_size")
    assert verdict(checks) is Verdict.FIX
    _, checks = _results(outdir, "page_a4")
    assert verdict(checks) is Verdict.READY      # MAY alone does not stop a filing
    _, checks = _results(outdir, "scan_300dpi")
    assert verdict(checks) is Verdict.CHECK


def test_locked_file_stops_after_security(outdir):
    _, checks = _results(outdir, "security_user_password")
    assert [c.check_id for c in checks] == ["DR-001", "DR-002"]


def test_messages_name_pages_and_remedy(outdir):
    _, checks = _results(outdir, "page_out_of_order")
    msg = next(c for c in checks if c.check_id == "DR-011").message
    assert "page 2 follows page 3" in msg
    _, checks = _results(outdir, "color_photo")
    c = next(c for c in checks if c.check_id == "DR-005")
    assert c.pages == [1] and "3.5(a)(4)" in c.message


# ---------------------------------------------------------------------------
# Filed briefs: what must NOT fire
# ---------------------------------------------------------------------------

_REAL = sorted(p for p in (PROJECT_DIR / "test-data").glob("*.pdf")
               if not p.name.startswith(("compliance-", "hidden-text")))


@functools.lru_cache(maxsize=None)
def _real_checks(pdf):
    return {c.check_id: c for c in run_rendering_checks(pdf)}


needs_real = pytest.mark.skipif(not _REAL, reason="test-data/ briefs absent")


@needs_real
@pytest.mark.parametrize("pdf", _REAL, ids=lambda p: p.name[:40])
def test_filed_briefs_raise_no_false_structural_alarms(pdf):
    """Filed briefs open, are unlocked, letter-size, portrait, and have no
    all-black images. (Color, links, and the 72-DPI compressed scan are real
    properties of some of them and are asserted separately.)"""
    checks = _real_checks(pdf)
    for cid in ("DR-001", "DR-002", "DR-003", "DR-004", "DR-007"):
        assert checks[cid].status is Status.PASS, (cid, checks[cid].message)


@needs_real
@pytest.mark.parametrize("pdf", _REAL, ids=lambda p: p.name[:40])
def test_ocr_misreads_are_not_sequence_errors(pdf):
    """Two OCR'd briefs read a printed "9" as "4" and "3" as "8"; neither is
    a misassembled document."""
    c = _real_checks(pdf)["DR-011"]
    assert c.status is Status.PASS, c.message


def _real(digest):
    """A filed brief, found by a digest of its bytes. This file is public and
    the briefs are not ours to name, so they are never referred to by name."""
    hits = [p for p in _REAL
            if hashlib.sha256(p.read_bytes()).hexdigest()[:16] == digest]
    if not hits:
        pytest.skip(f"brief {digest} not in test-data/")
    return hits[0]


@needs_real
def test_word_heading_color_is_muted_not_conspicuous():
    """Word's default heading blue (54, 95, 145) ranks MAY; the same brief's
    pure-blue citation text, whose links were lost, ranks FIX."""
    checks = _real_checks(_real("14209b86aa9482fa"))
    assert "TABLE OF AUTHORITIES" in checks["DR-006"].message
    assert "TABLE OF AUTHORITIES" not in checks["DR-005"].message
    assert checks["DR-005"].level is Level.FIX


@needs_real
def test_compressed_scan_is_caught_at_72_dpi():
    c = _real_checks(_real("6ae36884e2171195"))["DR-008"]
    assert c.failed and c.level is Level.FIX and "72 DPI" in c.message
