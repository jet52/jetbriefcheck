"""Offline tests for dev/model_eval.py's comparison logic (no models, no briefs)."""

import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "model_eval", Path(__file__).resolve().parent.parent / "dev" / "model_eval.py")
model_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(model_eval)


def r(cid, passed, applicable=True, severity="correction"):
    return {"check_id": cid, "name": cid, "passed": passed, "applicable": applicable,
            "severity": severity, "message": f"{cid} message"}


def test_status_distinguishes_na_from_undetermined_and_omitted():
    assert model_eval.status(r("X", True)) == "pass"
    assert model_eval.status(r("X", False)) == "fail"
    assert model_eval.status(r("X", True, applicable=False)) == "n/a"
    assert model_eval.status(r("X", False, applicable=False)) == "undetermined"
    assert model_eval.status(None) == "omitted"


def test_compare_classifies_missed_extra_other():
    base = {"A": r("A", False), "B": r("B", True), "C": r("C", True), "D": r("D", True, False)}
    cand = {"A": r("A", True), "B": r("B", False), "D": r("D", True, False)}
    out = model_eval.compare_results(base, cand, ["A", "B", "C", "D"])
    kinds = {row["check_id"]: row["kind"] for row in out["rows"]}
    assert kinds == {"A": "missed", "B": "extra", "C": "other"}
    assert out["counts"] == {"agree": 1, "missed": 1, "extra": 1, "other": 1}
    assert out["total"] == 4


def test_compare_includes_ids_outside_the_inventory():
    out = model_eval.compare_results({"Z": r("Z", False)}, {}, ["A"])
    assert out["total"] == 2
    assert {row["check_id"] for row in out["rows"]} == {"Z"}


def test_known_check_ids_reads_the_inventory():
    ids = model_eval.known_check_ids()
    assert ids and ids[0] == "SEC-001" and len(ids) == len(set(ids))
