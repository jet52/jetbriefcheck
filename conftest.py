"""Pytest configuration — add skill/ to import path so tests can import core.*"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent / "skill"))

import pytest


@pytest.fixture(scope="session")
def district_fixtures_dir(tmp_path_factory):
    """Build every synthetic district-court fixture once per session.

    Four test modules read them; building per module quadrupled the cost of
    the page-limit fixtures. Returns (directory, {name: manifest entry})."""
    sys.path.insert(0, str(Path(__file__).parent / "tests"))
    import district_fixtures as dfx

    out = tmp_path_factory.mktemp("district")
    return out, {e["name"]: e for e in dfx.build_all(out)}
