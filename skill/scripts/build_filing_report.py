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
                  "message": "...", "pages": [2]}]}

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

from core.district_definitions import semantic_result  # noqa: E402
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
    return checks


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
