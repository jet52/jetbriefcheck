"""Guard against drift between the check implementations and the docs.

Three places describe the check inventory and must agree:

* ``skill/core/`` — the implementations, the only source that actually runs;
* ``skill/references/check-definitions.md`` — the reference the semantic
  evaluation is written against;
* ``skill/workflows/appellate.md`` — the appellate workflow, self-contained
  with inline check guidance and rule text.

Drift here is not cosmetic.  PRV-001 (minor names redacted, N.D.R.Ct.
3.4(b)(1)(C) and Rule 14(a)(5)) was fully specified in both documents,
listed as applying to every brief type, and referenced by name in the
evaluation prompt — but was never added to ``SEMANTIC_CHECKS``, so it never
ran.  A brief exposing a minor's name would have passed silently.  These
tests would have caught it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR / "skill"))

from core.semantic_definitions import SEMANTIC_CHECKS
from core.models import (
    BriefMetadata,
    BriefType,
    ComplianceReport,
    Recommendation,
)

SKILL_DIR = PROJECT_DIR / "skill"
CHECK_ID_RE = re.compile(r"\b([A-Z]{2,4}-\d{3})\b")
QUOTED_ID_RE = re.compile(r"[\"']([A-Z]{2,4}-\d{3})[\"']")


RETIRED_HEADING = "## Retired Check IDs"


def _ids_in_markdown(path: Path) -> set[str]:
    """Check ids named in a document, excluding any retired-id section.

    A retired id stays documented so it is never reassigned — reports
    already issued carry it — but it is deliberately not implemented, so it
    must not count as drift.
    """
    text = path.read_text()
    if RETIRED_HEADING in text:
        body, retired = text.split(RETIRED_HEADING, 1)
        # The retired section runs to the next top-level heading.
        rest = retired.split("\n## ", 1)
        text = body + (rest[1] if len(rest) > 1 else "")
    return set(CHECK_ID_RE.findall(text))


# Only the id at the head of a bullet is retired — the prose explaining a
# retirement routinely names the checks that absorbed its coverage.
RETIRED_ENTRY_RE = re.compile(r"^- \*\*([A-Z]{2,4}-\d{3})\*\*", re.MULTILINE)


def _retired_ids() -> set[str]:
    text = (SKILL_DIR / "references" / "check-definitions.md").read_text()
    if RETIRED_HEADING not in text:
        return set()
    section = text.split(RETIRED_HEADING, 1)[1].split("\n## ", 1)[0]
    return set(RETIRED_ENTRY_RE.findall(section))


# The district-court pre-filing checks share skill/core/ with the appellate
# engine but belong to a different skill, documented with it. Their ids all
# start with "D" (DR- rendering, and so on); no appellate prefix does.
DISTRICT_ID_RE = re.compile(r"^D[A-Z]-\d{3}$")


def _ids_in_core() -> set[str]:
    found: set[str] = set()
    for py in (SKILL_DIR / "core").glob("*.py"):
        found |= set(QUOTED_ID_RE.findall(py.read_text()))
    return {i for i in found if not DISTRICT_ID_RE.match(i)}


@pytest.fixture(scope="module")
def core_ids() -> set[str]:
    return _ids_in_core()


@pytest.fixture(scope="module")
def definition_ids() -> set[str]:
    return _ids_in_markdown(SKILL_DIR / "references" / "check-definitions.md")


@pytest.fixture(scope="module")
def skill_md_ids() -> set[str]:
    return _ids_in_markdown(SKILL_DIR / "workflows" / "appellate.md")


class TestCheckInventory:

    def test_every_implemented_check_is_documented(self, core_ids, definition_ids):
        missing = sorted(core_ids - definition_ids)
        assert not missing, (
            f"implemented but absent from check-definitions.md: {missing}"
        )

    def test_every_documented_check_is_implemented(self, core_ids, definition_ids):
        """The PRV-001 failure mode: documented, described, never run."""
        missing = sorted(definition_ids - core_ids)
        assert not missing, (
            f"documented in check-definitions.md but not implemented: {missing}"
        )

    def test_skill_md_matches_implementations(self, core_ids, skill_md_ids):
        """The appellate workflow carries the guidance inline — it must be complete."""
        assert sorted(skill_md_ids) == sorted(core_ids), (
            f"only in SKILL.md: {sorted(skill_md_ids - core_ids)}; "
            f"only in core: {sorted(core_ids - skill_md_ids)}"
        )

    def test_retired_ids_are_not_implemented(self):
        """A retired id must stay retired — never quietly reassigned."""
        retired = _retired_ids()
        assert retired, "expected at least one documented retired id"
        clash = sorted(retired & _ids_in_core())
        assert not clash, f"retired ids back in use: {clash}"

    def test_retired_ids_are_gone_from_skill_md(self):
        """A retired check must not appear in the appellate workflow."""
        skill_ids = _ids_in_markdown(SKILL_DIR / "workflows" / "appellate.md")
        clash = sorted(_retired_ids() & skill_ids)
        assert not clash, f"retired ids still listed in SKILL.md: {clash}"

    def test_semantic_check_ids_are_unique(self):
        ids = [c[0] for c in SEMANTIC_CHECKS]
        duplicates = sorted({i for i in ids if ids.count(i) > 1})
        assert not duplicates, f"duplicate semantic check ids: {duplicates}"

    def test_prv_001_is_registered(self):
        """Explicit guard on the check that was missing.

        Minor identity protection is the highest-consequence privacy check in
        the set; a silent omission here exposes a child's name.
        """
        ids = [c[0] for c in SEMANTIC_CHECKS]
        assert "PRV-001" in ids

    def test_privacy_checks_apply_to_all_brief_types(self):
        """PRV checks are case-type triggered, not brief-type limited."""
        for check in SEMANTIC_CHECKS:
            check_id, _, _, applicable_types = check[0], check[1], check[2], check[3]
            if check_id.startswith("PRV-"):
                assert applicable_types is None, (
                    f"{check_id} should apply to all brief types"
                )


# ---------------------------------------------------------------------------
# Structurally undeterminable checks
# ---------------------------------------------------------------------------

class TestUndeterminableChecks:
    """Checks a PDF can never answer must not report as passed.

    COV-001 (physical cover color) describes a real Rule 32(a)(2)
    requirement that PDF analysis cannot reach — cover color is not recorded
    in the file.  It previously returned passed=True with the caveat buried
    in the message, so it sat in the report's "Passed Checks" list and a
    brief with the wrong cover stock showed a passing COV-001.
    """

    @pytest.mark.parametrize("brief_type", [
        BriefType.APPELLANT, BriefType.APPELLEE, BriefType.REPLY,
        BriefType.AMICUS, BriefType.PETITION_REHEARING, BriefType.UNKNOWN,
    ])
    def test_cover_color_is_undetermined_for_every_brief_type(self, brief_type):
        from core.checks_mechanical import _check_cover_color
        result = _check_cover_color(BriefMetadata(brief_type=brief_type))
        assert result.applicable is False
        assert result.passed is False
        assert result.failed is False, "must not manufacture a finding either"
        assert "not determined" in result.message.lower()

    def test_cover_color_still_names_the_expected_color(self):
        """Undetermined must not mean uninformative — the clerk needs the color."""
        from core.checks_mechanical import _check_cover_color
        result = _check_cover_color(BriefMetadata(brief_type=BriefType.APPELLANT))
        assert "blue" in result.message.lower()
        assert "check by eye" in result.message.lower()

    def test_neither_appears_in_passed_checks(self):
        """The report groups by these properties, so assert on them directly."""
        from core.checks_mechanical import _check_cover_color
        meta = BriefMetadata(brief_type=BriefType.APPELLANT)
        report = ComplianceReport(
            brief_type=BriefType.APPELLANT,
            recommendation=Recommendation.ACCEPT,
            results=[_check_cover_color(meta)],
        )
        assert report.passed_checks == []
        assert report.failed_checks == []
        assert {r.check_id for r in report.inapplicable_checks} == {"COV-001"}

    def test_undetermined_checks_do_not_change_the_recommendation(self):
        from core.checks_mechanical import _check_cover_color
        from core.recommender import compute_recommendation
        meta = BriefMetadata(brief_type=BriefType.APPELLANT)
        results = [_check_cover_color(meta)]
        rec, reasoning = compute_recommendation(results)
        assert rec == Recommendation.ACCEPT
        # ...but the reader is told what was never verified
        assert "COV-001" in reasoning


# ---------------------------------------------------------------------------
# Brief-type gating: not applicable vs not determined
# ---------------------------------------------------------------------------

class TestGatedCheckResult:
    """A skipped check must say *why* it was skipped.

    Fifteen semantic checks are gated on brief type, plus PG-001 and REC-001
    on the mechanical side. When the type is known, skipping an amicus check
    on an appellant brief is a genuine exclusion. When the type is UNKNOWN,
    the same checks are skipped for want of a classification — a brief does
    not stop needing a Statement of Issues because its cover could not be
    read — and three of them are REJECT severity (SEC-006, SEC-008, SEC-009).
    """

    def _gated(self, brief_type):
        from core.semantic_definitions import gated_check_result
        from core.models import Severity
        return gated_check_result(
            "SEC-006", "Statement of Issues", "28(b)(4)",
            Severity.REJECT, brief_type)

    def test_known_type_is_not_applicable(self):
        r = self._gated(BriefType.AMICUS)
        assert r.applicable is False
        assert r.passed is True
        assert "not applicable" in r.message.lower()

    def test_unknown_type_is_not_determined(self):
        r = self._gated(BriefType.UNKNOWN)
        assert r.applicable is False
        assert r.passed is False
        assert "not determined" in r.message.lower()
        assert "not applicable" not in r.message.lower()

    def test_neither_becomes_a_finding(self):
        for bt in (BriefType.AMICUS, BriefType.UNKNOWN):
            assert self._gated(bt).failed is False

    def test_unknown_type_gates_every_type_specific_check(self):
        """All 16 must be reported, none silently dropped."""
        from core.semantic_definitions import gated_check_result
        gated = [c for c in SEMANTIC_CHECKS
                 if c[3] is not None and BriefType.UNKNOWN not in c[3]]
        assert len(gated) == 16, f"inventory changed: {len(gated)} gated checks"
        for cid, name, rule, _types, severity, _desc in gated:
            r = gated_check_result(cid, name, rule, severity, BriefType.UNKNOWN)
            assert r.passed is False and r.applicable is False, cid

    def test_page_limit_is_not_determined_when_type_unknown(self):
        from core.checks_mechanical import _check_page_limit
        r = _check_page_limit(BriefMetadata(brief_type=BriefType.UNKNOWN, total_pages=44))
        assert r.applicable is False
        assert r.passed is False
        assert "not determined" in r.message.lower()
        assert "44 pages" in (r.details or ""), "should still report what it measured"

    def test_record_citations_not_determined_when_type_unknown(self):
        from core.checks_mechanical import _check_record_citations
        r = _check_record_citations(BriefMetadata(brief_type=BriefType.UNKNOWN))
        assert r.passed is False and r.applicable is False
        assert "not determined" in r.message.lower()

    def test_record_citations_still_not_applicable_for_amicus(self):
        from core.checks_mechanical import _check_record_citations
        r = _check_record_citations(BriefMetadata(brief_type=BriefType.AMICUS))
        assert r.passed is True and r.applicable is False
        assert "not applicable" in r.message.lower()


@pytest.mark.parametrize("heading", [
    "CERTIFICATE OF COMPLIANCE",
    "CERTIFICATION OF COMPLIANCE",
    "Certificate of Compliance",
])
def test_certificate_of_compliance_variants_detected(heading):
    """SEC-013 once missed the "CERTIFICATION OF COMPLIANCE" variant."""
    from core.checks_mechanical import _check_certificate_of_compliance
    m = BriefMetadata()
    m.full_text = f"...\n{heading}\nThis brief complies with the page limitation.\n"
    assert _check_certificate_of_compliance(m).passed
