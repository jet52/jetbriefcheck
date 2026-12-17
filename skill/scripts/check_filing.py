#!/usr/bin/env python3
"""Pre-filing check for a North Dakota district-court document.

Usage:
    python check_filing.py <path-to-pdf> [--output-dir DIR]

Reads the caption to decide which court the document is for. A Supreme Court
filing is routed to jetbriefcheck (exit code 3, and the intermediate JSON
says so). A district-court filing gets the concealed-text scan and every
mechanical check — rendering, structure, privacy, and the Rule 56 brief
limits — and an intermediate JSON listing the content checks Claude answers
by reading. build_filing_report.py merges the two into the report.

Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_DIR))

from core.checks_privacy import run_privacy_checks  # noqa: E402
from core.checks_rendering import run_rendering_checks  # noqa: E402
from core.checks_rule56 import run_rule56_checks  # noqa: E402
from core.checks_structure import run_structure_checks  # noqa: E402
from core.court_classifier import Court, identify_filing  # noqa: E402
from core.district_definitions import VISUAL_CHECKS, applicable_semantic_checks  # noqa: E402
from core.filing_models import FilingCheck, Level, Status  # noqa: E402
from core.hidden_text import HiddenTextReview, redact_concealed, scan_pdf  # noqa: E402
from core.intake import (  # noqa: E402
    DISTRICT_APPROVED, FORMAT_NAMES, IMAGE_FORMATS, OTHER, PDF, image_to_pdf, sniff)

EXIT_ROUTED_TO_SUPREME = 3
# Page images Claude reads at most, when the user agrees; past this the first
# three and the last two pages are read (caption, opening paragraphs, and the
# signature).
MAX_VISUAL_PAGES = 8


def scan_block(checks: list[FilingCheck], page_count: int) -> dict:
    """Which pages are scans, which structure checks a reading of the page
    images could settle, and which pages to read. Empty lists when the file
    has a real text layer throughout."""
    by_id = {c.check_id: c for c in checks}
    scanned = set()
    for cid in ("DR-009", "DR-013"):      # image-only pages; OCR-layer pages
        c = by_id.get(cid)
        if c and c.status is not Status.PASS:
            scanned.update(c.pages)
    if not scanned:
        return {"scanned_pages": [], "visual_checks": [], "pages_to_read": []}
    visual = []
    for cid, (name, ref, level, question) in VISUAL_CHECKS.items():
        c = by_id.get(cid)
        if c is None or c.status is Status.UNDETERMINED:
            visual.append({"check_id": cid, "name": name, "question": question})
    if not visual:
        return {"scanned_pages": sorted(scanned), "visual_checks": [],
                "pages_to_read": []}
    pages = list(range(1, page_count + 1))
    if len(pages) > MAX_VISUAL_PAGES:
        pages = pages[:3] + pages[-2:]
    return {"scanned_pages": sorted(scanned), "visual_checks": visual,
            "pages_to_read": pages}


# Rendering checks that describe a PDF's internals. On an image converted for
# checking they would describe the conversion, not the filing.
PDF_INTERNALS = ("DR-002", "DR-010", "DR-012", "DR-013")


def format_check(fmt: str) -> FilingCheck:
    c = FilingCheck("DR-014", "Approved file format", "N.D.R.Ct. 3.5(b)(1)",
                    Status.PASS)
    name = FORMAT_NAMES[fmt]
    if fmt in DISTRICT_APPROVED:
        c.message = f"{name} is an approved e-filing format."
    elif fmt == OTHER:
        c.status = Status.UNDETERMINED
        c.message = ("The file is not a PDF or an image this checker reads "
                     "(PDF, TIFF, PNG, JPEG). Rule 3.5(b)(1) also approves "
                     "WordPerfect and ASCII text, which are not checked here.")
    else:
        c.status, c.level = Status.FAIL, Level.FIX
        c.message = (f"A {name} image is not an approved e-filing format. Rule "
                     "3.5(b)(1) approves WordPerfect (.wpd), TIFF (.tif), PDF, "
                     "and ASCII text (.txt); convert it to PDF before filing.")
    return c


def image_adjustments(checks: list[FilingCheck], conv, fmt: str) -> None:
    """Restate the rendering checks for a converted image, in place."""
    name = FORMAT_NAMES[fmt]
    for c in checks:
        if c.check_id == "DR-001":
            c.status, c.message, c.pages = Status.PASS, (
                f"The {name} image opened: {conv.pages} page(s), checked as "
                "page images."), []
        elif c.check_id in PDF_INTERNALS:
            c.status, c.message, c.pages = Status.PASS, (
                "Not applicable to an image file."), []
        elif c.check_id in ("DR-003", "DR-008") and conv.size_unknown:
            c.status, c.level = Status.UNDETERMINED, Level.MAY
            c.pages = list(conv.size_unknown)
            c.message = (f"Page(s) {', '.join(map(str, conv.size_unknown))}: "
                         "the image carries no usable resolution and is not "
                         "letter-proportioned, so its page size and scan "
                         "resolution are unknown.")
        elif c.check_id == "DR-003" and conv.size_inferred:
            c.message += (" (The image carries no usable resolution; its size "
                          "was taken from its letter proportions.)")


def check_to_dict(c: FilingCheck) -> dict:
    d = asdict(c)
    d["status"] = c.status.value
    d["level"] = c.level.value
    return d


def _first_page_text(pdf_path: Path) -> tuple[str, str, int]:
    """(first-page text, full text, page count); empty on an unreadable file,
    which the rendering checks report."""
    try:
        import fitz
        fitz.TOOLS.mupdf_display_errors(False)
        doc = fitz.open(str(pdf_path))
        if doc.needs_pass:
            return "", "", doc.page_count
        pages = [p.get_text() for p in doc]
        return (pages[0] if pages else ""), "\n\n".join(pages), len(pages)
    except Exception:
        return "", "", 0
    finally:
        try:
            fitz.TOOLS.mupdf_display_errors(True)
        except Exception:
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdf")
    ap.add_argument("--output-dir", default=None,
                    help="Directory for output files (default: same as PDF)")
    args = ap.parse_args()

    pdf_path = Path(args.pdf).resolve()
    if not pdf_path.exists():
        print(f"Error: file not found: {pdf_path}", file=sys.stderr)
        return 1
    out_dir = Path(args.output_dir) if args.output_dir else pdf_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)

    # An image is converted to a PDF and checked as a scan; the report still
    # names the file the user gave.
    fmt = sniff(pdf_path)
    if fmt == OTHER and pdf_path.suffix.lower() == ".pdf":
        fmt = PDF    # empty or damaged: DR-001 says what is wrong with it
    conv = image_to_pdf(pdf_path, out_dir) if fmt in IMAGE_FORMATS else None
    check_path = conv.pdf_path if conv else pdf_path

    first, full_text, page_count = _first_page_text(check_path)
    ident = identify_filing(first)
    out_path = out_dir / f"{pdf_path.stem}-filing.json"

    if ident.court is Court.SUPREME:
        out_path.write_text(json.dumps({
            "pdf_path": str(pdf_path), "court": "supreme",
            "route": "jetbriefcheck",
            "message": "This document is captioned for the North Dakota "
                       "Supreme Court; check it with jetbriefcheck, which "
                       "applies the Rules of Appellate Procedure.",
        }, indent=2), encoding="utf-8")
        print(f"ROUTE: Supreme Court caption; use jetbriefcheck.", file=sys.stderr)
        print(str(out_path))
        return EXIT_ROUTED_TO_SUPREME

    # Concealed text first, before any of the document's text is used: the
    # model that reads the intermediate JSON must see the document a person
    # sees. Full payload goes to the sidecar (read by people); the JSON gets
    # locations and counts only.
    print("Scanning for concealed text...", file=sys.stderr)
    try:
        hidden = scan_pdf(check_path) if page_count else HiddenTextReview.unavailable(
            "the file could not be read")
    except Exception as exc:  # pragma: no cover - defensive
        hidden = HiddenTextReview.unavailable(f"scan failed: {exc}")
    hidden_path = out_dir / f"{pdf_path.stem}-hiddentext.json"
    hidden_path.write_text(json.dumps(hidden.to_dict(), indent=2),
                           encoding="utf-8")
    full_text, removed = redact_concealed(full_text, hidden)

    print("Running checks...", file=sys.stderr)
    if fmt == OTHER:
        checks = [format_check(fmt)]
        readable = False
    else:
        checks = run_rendering_checks(check_path)
        if conv:
            image_adjustments(checks, conv, fmt)
        checks.append(format_check(fmt))
        readable = not any(c.check_id in ("DR-001", "DR-002") and c.failed
                           for c in checks)
    if readable:
        checks += run_structure_checks(check_path, ident)
        checks += run_privacy_checks(check_path, ident)
        checks += run_rule56_checks(check_path, ident)

    semantic = [
        {"check_id": cid, "name": name, "ref": ref, "level": level.value,
         "question": q}
        for cid, name, ref, level, q in applicable_semantic_checks(
            ident.doc_type, ident.case_type)
    ] if readable else []

    out_path.write_text(json.dumps({
        "pdf_path": str(pdf_path),
        "source_format": fmt,
        "checked_path": str(check_path),
        "court": ident.court.value,
        "identity": {
            "county": ident.county,
            "judicial_district": ident.judicial_district,
            "case_number": ident.case_number.raw if ident.case_number else None,
            "case_type": ident.case_type.value,
            "doc_type": ident.doc_type.value,
            "title": ident.title,
            "brief_kind": ident.brief_kind.value if ident.brief_kind else None,
            "rule56": ident.rule56,
            "signals": ident.signals,
        },
        "page_count": page_count,
        "checks": [check_to_dict(c) for c in checks],
        "semantic_checks": semantic,
        "scan": scan_block(checks, page_count) if readable else
                {"scanned_pages": [], "visual_checks": [], "pages_to_read": []},
        "full_text": full_text,
        "hidden_text": hidden.summary_dict(),
        "hidden_text_path": str(hidden_path),
        "hidden_text_redacted_from_full_text": removed,
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Court: {ident.court.value}; document: {ident.doc_type.value}; "
          f"{sum(c.failed for c in checks)} finding(s).", file=sys.stderr)
    print(str(out_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
