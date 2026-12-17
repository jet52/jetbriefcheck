#!/usr/bin/env python3
"""Identify which court a filing is for, to choose the workflow that checks it.

Usage:
    python identify_court.py <path-to-pdf>

Reads the caption on the first page (core.court_classifier) and prints one
JSON object:

    {"court": "supreme" | "district" | "unknown",
     "workflow": "appellate" | "district" | null,
     "signals": [...], "title": "...", "case_number": "..." | null}

Exit codes: 0 when the court is identified, 4 when it is not (the caption does
not say; the skill then judges from the content or asks), 1 on a missing or
unreadable file. The district case number a Supreme Court brief's cover
carries is not, by itself, a district signal: the classifier lets an
"In the Supreme Court" heading decide.

Nothing here calls a model.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from core.court_classifier import Court, identify_filing  # noqa: E402

EXIT_UNKNOWN = 4
WORKFLOW = {Court.SUPREME: "appellate", Court.DISTRICT: "district"}


def first_page_text(pdf_path: Path) -> str:
    try:
        import pymupdf as fitz
    except ImportError:  # PyMuPDF before 1.24.3 has only the fitz name
        import fitz
    fitz.TOOLS.mupdf_display_errors(False)
    try:
        doc = fitz.open(str(pdf_path))
        if doc.needs_pass or doc.page_count == 0:
            return ""
        return doc[0].get_text()
    finally:
        fitz.TOOLS.mupdf_display_errors(True)


def identify(pdf_path: Path) -> dict:
    ident = identify_filing(first_page_text(pdf_path))
    return {
        "court": ident.court.value,
        "workflow": WORKFLOW.get(ident.court),
        "signals": list(ident.signals),
        "title": ident.title,
        "case_number": ident.case_number.raw if ident.case_number else None,
    }


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.split("\n\n")[1], file=sys.stderr)
        return 1
    pdf_path = Path(sys.argv[1]).resolve()
    if not pdf_path.exists():
        print(f"Error: file not found: {pdf_path}", file=sys.stderr)
        return 1
    try:
        result = identify(pdf_path)
    except Exception as e:  # unreadable PDF: the skill decides from the content
        print(f"Error: could not read {pdf_path.name}: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["workflow"] else EXIT_UNKNOWN


if __name__ == "__main__":
    sys.exit(main())
