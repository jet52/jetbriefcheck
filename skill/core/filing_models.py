"""Data model for district-court pre-filing checks.

Kept apart from ``models.py`` on purpose. The appellate checker's
``Severity`` and ``Recommendation`` describe what a Supreme Court clerk does
with a brief (accept, correction letter, reject); this checker tells a
lawyer, before filing, what a district-court clerk is likely to reject under
N.D.R.Ct. 3.5 and Appendix K. Sharing one enum would blur the two.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class Level(Enum):
    """How much a failed check matters to someone about to file."""
    FIX = "fix"      # the clerk will likely reject the filing
    MAY = "may"      # the clerk may reject; fixing it is the safe course
    RULE = "rule"    # breaks a rule the court enforces, not the clerk
    INFO = "info"    # worth knowing; not a rejection ground


class Status(Enum):
    PASS = "pass"
    FAIL = "fail"
    # Not evaluated or not determinable from the PDF. Never reported as
    # passed: the filer has to look.
    UNDETERMINED = "undetermined"


class Verdict(Enum):
    READY = "ready"            # nothing found that a clerk would reject
    FIX = "fix"                # at least one likely rejection
    CHECK = "check"            # nothing certain, but something must be looked at


@dataclass
class FilingCheck:
    check_id: str
    name: str
    ref: str                    # the rule or Appendix K provision a clerk would cite
    status: Status
    level: Level = Level.FIX    # meaningful when status is FAIL
    message: str = ""
    pages: list[int] = field(default_factory=list)   # 1-indexed
    details: Optional[str] = None

    @property
    def failed(self) -> bool:
        return self.status is Status.FAIL


def verdict(checks: list[FilingCheck]) -> Verdict:
    """Any likely rejection decides it; otherwise anything undetermined.

    MAY, RULE, and INFO findings are reported but do not by themselves stop a
    filing: the clerk's rejection grounds are Appendix K's, and a rule the
    court enforces later is the court's call.
    """
    if any(c.failed and c.level is Level.FIX for c in checks):
        return Verdict.FIX
    if any(c.status is Status.UNDETERMINED for c in checks):
        return Verdict.CHECK
    return Verdict.READY
