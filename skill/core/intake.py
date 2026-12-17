"""What kind of file was uploaded, and a PDF to check when it is an image.

The checks measure PDFs. A filing can also arrive as an image: N.D.R.Ct.
3.5(b)(1) approves TIFF for district-court e-filing (with WordPerfect, PDF,
and ASCII text), and a user may upload a PNG or JPEG photo or scan. An image
is converted to a PDF, one page per image frame, and checked as a scan; the
checks that describe a PDF's internals (end-of-file marker, security,
fonts, links, OCR layer) describe the conversion, not the filing, and are
replaced by what can be said about the image.

The format is read from the file's first bytes, not its extension.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

PDF, TIFF, PNG, JPEG, OTHER = "pdf", "tiff", "png", "jpeg", "other"
IMAGE_FORMATS = (TIFF, PNG, JPEG)

# N.D.R.Ct. 3.5(b)(1): WordPerfect (.wpd), TIFF, PDF, ASCII text.
DISTRICT_APPROVED = {PDF, TIFF}
FORMAT_NAMES = {PDF: "PDF", TIFF: "TIFF", PNG: "PNG", JPEG: "JPEG",
                OTHER: "unrecognized"}

LETTER_PT = (612.0, 792.0)
# How far an image's declared page size may be from 8.5 x 11 and still be
# taken at its word; past this, proportions decide (see page_size_for).
SIZE_SLACK_PT = 0.15 * 72
# Letter is 8.5:11 = 0.7727. A scan cropped by a few pixels stays within 2%.
LETTER_ASPECT = 8.5 / 11
ASPECT_SLACK = 0.02


def sniff(path: str | Path) -> str:
    """The file's format from its magic bytes."""
    try:
        head = Path(path).read_bytes()[:1024]
    except OSError:
        return OTHER
    if b"%PDF-" in head:          # a PDF may carry junk before its header
        return PDF
    if head[:4] in (b"II*\x00", b"MM\x00*"):
        return TIFF
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return PNG
    if head[:3] == b"\xff\xd8\xff":
        return JPEG
    return OTHER


@dataclass
class Conversion:
    pdf_path: Path
    source_format: str
    pages: int
    # Pages whose size came from their proportions because the image's
    # resolution was missing or implausible (1-indexed).
    size_inferred: list[int]
    # Pages whose size could not be settled either way.
    size_unknown: list[int]


def page_size_for(width_px: int, height_px: int,
                  xres: float, yres: float) -> tuple[tuple[float, float], str]:
    """(page size in points, how it was decided: 'declared', 'inferred', or
    'unknown').

    An image's declared resolution sets its page size. Many images carry
    none (MuPDF then assumes 96 dpi, which makes a 200-dpi letter scan 17.7
    inches tall), so a declared size far from 8.5 x 11 is tested against
    letter proportions before it is believed.
    """
    w = width_px / (xres or 96) * 72
    h = height_px / (yres or 96) * 72
    portrait = (min(w, h), max(w, h))
    if (abs(portrait[0] - LETTER_PT[0]) <= SIZE_SLACK_PT
            and abs(portrait[1] - LETTER_PT[1]) <= SIZE_SLACK_PT):
        return (w, h), "declared"
    short, long_ = sorted((width_px, height_px))
    if abs(short / long_ - LETTER_ASPECT) <= ASPECT_SLACK:
        return (LETTER_PT if height_px >= width_px
                else (LETTER_PT[1], LETTER_PT[0])), "inferred"
    return (w, h), "unknown"


def image_to_pdf(path: str | Path, out_dir: str | Path) -> Optional[Conversion]:
    """Convert an image (every frame of a multi-page TIFF) to a PDF in
    *out_dir*, one page per frame, the image filling the page. None when the
    file is not an image PyMuPDF can read."""
    try:
        import pymupdf as fitz
    except ImportError:  # PyMuPDF before 1.24.3 has only the fitz name
        import fitz

    path = Path(path)
    fmt = sniff(path)
    if fmt not in IMAGE_FORMATS:
        return None
    try:
        src = fitz.open(str(path))
        flat = fitz.open("pdf", src.convert_to_pdf())
    except Exception:
        return None
    out = fitz.open()
    inferred, unknown = [], []
    for i, page in enumerate(flat):
        imgs = page.get_images(full=True)
        if not imgs:
            continue
        xref = imgs[0][0]
        pix = fitz.Pixmap(flat, xref)
        frame = src[i] if i < src.page_count else None
        # The frame's page rect encodes its declared resolution.
        xres = pix.width / (frame.rect.width / 72) if frame else 96
        yres = pix.height / (frame.rect.height / 72) if frame else 96
        (w, h), how = page_size_for(pix.width, pix.height, xres, yres)
        if how == "inferred":
            inferred.append(i + 1)
        elif how == "unknown":
            unknown.append(i + 1)
        newp = out.new_page(width=w, height=h)
        newp.insert_image(newp.rect, stream=flat.extract_image(xref)["image"])
    if out.page_count == 0:
        return None
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = out_dir / f"{path.stem}-converted.pdf"
    out.save(str(pdf_path), deflate=True)
    return Conversion(pdf_path, fmt, out.page_count, inferred, unknown)
