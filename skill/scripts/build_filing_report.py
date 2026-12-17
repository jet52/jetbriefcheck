#!/usr/bin/env python3
"""Merge the mechanical checks and Claude's content review into the report.

Usage:
    python build_filing_report.py --intermediate <stem>-filing.json \
        [--semantic <stem>-filing-semantic.json] [--output-dir DIR] \
        [--model-note TEXT]

The semantic file is optional. Every content check listed in the
intermediate JSON that the semantic file does not answer — because the file
is missing, the entry is missing, or its "passed" is null — is reported as
not determined. None is ever reported as passed by default.

Semantic file shape:
    {"results": [{"check_id": "DC-001", "passed": true|false|null,
                  "message": "...", "pages": [2]}],
     "visual":  [{"check_id": "DS-009", "passed": true|false|null,
                  "message": "...", "pages": [1, 2]},
                 {"check_id": "DS-003", "passed": true, "message": "...",
                  "case_number": "09-2099-CV-00123", "upper_right": true}]}

"visual" is present only when the user agreed to have Claude read the page
images of a scan. Each entry replaces a structure check that is undetermined
or absent; a check measured from a real text layer is never overridden.

Writes <stem>-filing-report.html and <stem>-filing-result.json; prints the HTML
path.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from core.court_classifier import COUNTIES, COUNTY_CODES, _case_number  # noqa: E402
from core.district_definitions import (  # noqa: E402
    VISUAL_CHECKS, semantic_result, visual_result)
from core.filing_models import FilingCheck, Level, Status, verdict  # noqa: E402
from core.filing_report import build_filing_report  # noqa: E402


def _version() -> str:
    try:
        v = json.loads((PROJECT_DIR / "version.json").read_text(encoding="utf-8"))
        return f"v{v.get('version', '')}".rstrip("v")
    except Exception:
        return ""


def load_checks(intermediate: dict, semantic: dict | None) -> list[FilingCheck]:
    checks = [FilingCheck(
        c["check_id"], c["name"], c["ref"], Status(c["status"]),
        Level(c["level"]), c.get("message", ""), list(c.get("pages") or []),
        c.get("details")) for c in intermediate.get("checks", [])]
    answers = {r.get("check_id"): r for r in (semantic or {}).get("results", [])}
    for s in intermediate.get("semantic_checks", []):
        definition = (s["check_id"], s["name"], s["ref"], Level(s["level"]),
                      s["question"])
        checks.append(semantic_result(answers.get(s["check_id"]), definition))
    apply_visual(checks, (semantic or {}).get("visual") or [],
                 intermediate.get("identity") or {})
    return checks


def apply_visual(checks: list[FilingCheck], visual: list[dict],
                 identity: dict) -> None:
    """Merge page-image answers into the structure checks, in place."""
    by_id = {c.check_id: i for i, c in enumerate(checks)}
    answered = set()
    for item in visual:
        cid = item.get("check_id")
        if cid not in VISUAL_CHECKS:
            continue
        i = by_id.get(cid)
        if i is not None and checks[i].status is not Status.UNDETERMINED:
            continue          # measured from a real text layer: keep it
        new = visual_result(item, cid)
        if i is None:
            checks.append(new)
            by_id[cid] = len(checks) - 1
        else:
            checks[i] = new
        if new.status is not Status.UNDETERMINED:
            answered.add(cid)
        if cid == "DS-003":
            _visual_case_number(checks, by_id, item, identity)
    # Image-only pages: once every visual question is answered, the pages
    # were read, and what DR-009 could not check has been checked.
    i = by_id.get("DR-009")
    if i is not None and checks[i].status is Status.UNDETERMINED \
            and answered >= {"DS-001", "DS-003", "DS-009", "DS-010"}:
        c = checks[i]
        c.status, c.level = Status.FAIL, Level.INFO
        c.message = (f"Page(s) {', '.join(map(str, c.pages))} are images with "
                     "no text layer. Claude read the page images for the "
                     "caption, case number, paragraph numbering, and signature.")


def _visual_case_number(checks, by_id, item, identity) -> None:
    """DS-004 (county code) and DS-006 (position) follow from the case number
    Claude read off the image, when they were undetermined or absent."""
    num = _case_number(str(item.get("case_number") or ""))[0]
    county = identity.get("county")
    def put(cid, name, ref, status, level, message):
        i = by_id.get(cid)
        if i is not None and checks[i].status is not Status.UNDETERMINED:
            return
        c = FilingCheck(cid, name, ref, status, level,
                        "Read from the page image: " + message, pages=[1])
        if i is None:
            checks.append(c); by_id[cid] = len(checks) - 1
        else:
            checks[i] = c
    if num and county:
        ok = COUNTY_CODES.get(county) == num.county_code
        named = (COUNTIES[num.county_code - 1]
                 if 1 <= num.county_code <= len(COUNTIES) else "no county")
        put("DS-004", "Case number matches the county", "App. K(a)(1)",
            Status.PASS if ok else Status.FAIL, Level.FIX,
            f"{num.raw}; code {num.county_code:02d} is {named}"
            + ("." if ok else f", but the caption names {county} County."))
    if num and isinstance(item.get("upper_right"), bool):
        put("DS-006", "Case number in the upper right of page 1",
            "N.D.R.Ct. 3.1(e)",
            Status.PASS if item["upper_right"] else Status.FAIL, Level.MAY,
            "upper right of the first page." if item["upper_right"] else
            "the case number is not in the upper right of the first page.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--intermediate", required=True)
    ap.add_argument("--semantic", default=None)
    ap.add_argument("--output-dir", default=None)
    ap.add_argument("--model-note", default="",
                    help="One line shown under the verdict (e.g. the model "
                         "caveat when the user chose to continue on a "
                         "non-Opus model)")
    args = ap.parse_args()

    inter_path = Path(args.intermediate)
    inter = json.loads(inter_path.read_text(encoding="utf-8"))
    if inter.get("route"):
        print(f"Error: {inter.get('message')}", file=sys.stderr)
        return 3
    semantic = None
    if args.semantic and Path(args.semantic).exists():
        semantic = json.loads(Path(args.semantic).read_text(encoding="utf-8"))

    checks = load_checks(inter, semantic)
    hidden = None
    hp = inter.get("hidden_text_path")
    if hp and Path(hp).exists():
        hidden = json.loads(Path(hp).read_text(encoding="utf-8"))

    pdf = Path(inter["pdf_path"])
    out_dir = Path(args.output_dir) if args.output_dir else inter_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / f"{pdf.stem}-filing-report.html"
    html_path.write_text(build_filing_report(
        checks=checks, identity=inter.get("identity", {}), pdf_name=pdf.name,
        hidden=hidden, version=_version(), model_note=args.model_note),
        encoding="utf-8")

    v = verdict(checks)
    (out_dir / f"{pdf.stem}-filing-result.json").write_text(json.dumps({
        "verdict": v.value,
        "findings": [{"check_id": c.check_id, "status": c.status.value,
                      "level": c.level.value, "message": c.message,
                      "pages": c.pages, "ref": c.ref}
                     for c in checks if c.status is not Status.PASS],
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Verdict: {v.value}", file=sys.stderr)
    print(str(html_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
