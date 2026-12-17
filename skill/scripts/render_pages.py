#!/usr/bin/env python3
"""Render pages of a filing as PNG images for Claude to read.

Usage:
    python render_pages.py <path-to-pdf> --pages 1,2,7 [--out DIR] [--dpi 140]

Used only after the user agrees to have the page images of a scan read
(workflows/district.md, Phase 1.5): reading images uses more of their usage.
Writes <stem>-page-<n>.png into DIR (default: <stem>-pages/ next to the PDF)
and prints one JSON object: {"images": [{"page": n, "path": "..."}]}.

140 dpi puts a letter page at 1190 x 1540 pixels: 12-point type is legible,
and the image stays inside the size Claude reads without downscaling.
Nothing here calls a model.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("pdf")
    ap.add_argument("--pages", required=True,
                    help="comma-separated 1-indexed page numbers")
    ap.add_argument("--out", default=None)
    ap.add_argument("--dpi", type=int, default=140)
    args = ap.parse_args()

    try:
        import pymupdf as fitz
    except ImportError:  # PyMuPDF before 1.24.3 has only the fitz name
        import fitz

    pdf = Path(args.pdf).resolve()
    out = Path(args.out) if args.out else pdf.parent / f"{pdf.stem}-pages"
    out.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf))
    wanted = sorted({int(p) for p in args.pages.split(",") if p.strip()})
    images = []
    for n in wanted:
        if not 1 <= n <= doc.page_count:
            continue
        pix = doc[n - 1].get_pixmap(dpi=args.dpi, colorspace=fitz.csGRAY)
        path = out / f"{pdf.stem}-page-{n}.png"
        pix.save(str(path))
        images.append({"page": n, "path": str(path)})
    print(json.dumps({"images": images}))
    return 0 if images else 1


if __name__ == "__main__":
    sys.exit(main())
