"""Rendering checks for district-court e-filing.

What the Odyssey portal and the clerk see before anyone reads a word: whether
the file opens, whether it is locked, page size and orientation, color, scan
quality, external links, and whether every page is present and in order.

Sources:

* N.D.R.Ct. Appendix K(c)(4) — "legible, complete, of adequate quality, and
  in black and white"; (c)(10) — all pages included and in sequence.
* "Common Causes of Filing Format Errors" (ndcourts.gov, 2011) — 8.5 x 11
  portrait, scans above 200 DPI, no color images, no all-black images, no
  security, no external references. Its warnings about CID fonts and OCR
  predate modern word processors, which embed both routinely; those are
  reported as INFO only.

Color is ranked by risk rather than treated as one finding. The Filer's Guide
says why color matters: "documents containing any color are converted" to
TIFF and "sometimes [become] illegible." Photographs, highlighting, and
colored text are what the conversion damages and what a clerk sees, so they
rank FIX; a blue hyperlink, a small letterhead logo, or a faint scanner tint
rank MAY.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Optional

from core.filing_models import FilingCheck, Level, Status

try:  # PyMuPDF; absent in fallback mode
    import fitz
except ImportError:  # pragma: no cover - environment-dependent
    fitz = None

LETTER = (612.0, 792.0)
A4 = (595.3, 841.9)
SIZE_TOLERANCE_PT = 3.0

# Color thresholds, as the spread between the largest and smallest RGB
# channel on a 0-255 scale. Neutral grays have spread 0; scanner noise and
# JPEG artifacts in a gray scan stay in single digits.
STRONG_SPREAD = 40      # unmistakable color
# Text at or above this spread is conspicuous (red, pure blue, navy); below
# it, muted theme colors such as Word's default heading blue (54, 95, 145;
# spread 91), which several filed briefs in test-data/ carry and which
# convert to a legible dark gray. Conspicuous text ranks FIX, muted MAY.
CONSPICUOUS_TEXT_SPREAD = 128
SHADING_MIN_PT = 4.0    # a colored fill thinner than this is a rule or underline
FAINT_SPREAD = 12       # a tint a reader may not notice
STRONG_PIXEL_FRACTION = 0.005   # 0.5% strongly colored pixels -> color image
TINT_PIXEL_FRACTION = 0.20      # 20% faintly colored pixels -> tinted scan
SMALL_IMAGE_SQIN = 1.5          # a logo, not a photograph

# Scans.
SCAN_PAGE_COVERAGE = 0.70       # an image this much of the page is a scan
MIN_SCAN_DPI = 200              # the guide: "higher than 200 DPI"
DPI_TOLERANCE = 2.0

# All-black images.
BLACK_MIN_SQIN = 2.0
BLACK_LUMA = 24
BLACK_FRACTION = 0.95


def run_rendering_checks(pdf_path: str | Path) -> list[FilingCheck]:
    pdf_path = Path(pdf_path)
    opened = _check_file(pdf_path)
    if opened.failed or fitz is None:
        return [opened]
    doc = fitz.open(str(pdf_path))
    security = _check_security(doc)
    if doc.needs_pass:
        return [opened, security]
    checks = [opened, security, _check_page_size(doc), _check_orientation(doc)]
    checks += _check_color(doc)
    checks += [_check_black_images(doc), _check_scan_resolution(doc),
               _check_text_layer(doc), _check_links(doc),
               _check_page_sequence(doc), _check_fonts(doc), _check_ocr(doc)]
    doc.close()
    return checks


# ---------------------------------------------------------------------------
# File integrity and security
# ---------------------------------------------------------------------------

def _check_file(path: Path) -> FilingCheck:
    c = FilingCheck("DR-001", "File opens and is complete",
                    "Filing Format Errors guide; App. K(c)(4)", Status.PASS)
    if fitz is None:
        c.status, c.message = (Status.UNDETERMINED,
                               "PyMuPDF is not installed; the file was not "
                               "inspected.")
        return c
    data = path.read_bytes() if path.exists() else b""
    if not data:
        c.status, c.message = Status.FAIL, "The file is empty (zero bytes)."
        return c
    # A PDF ends with %%EOF; an upload cut short does not. MuPDF repairs
    # many such files silently, so opening is not proof of completeness.
    truncated = b"%%EOF" not in data[-1024:]
    fitz.TOOLS.mupdf_display_errors(False)   # damage is reported, not printed
    try:
        doc = fitz.open(str(path))
        repaired = getattr(doc, "is_repaired", False)
        if not doc.needs_pass:
            for page in doc:
                page.get_text()
        pages = doc.page_count
        doc.close()
    except Exception as exc:
        c.status, c.message = Status.FAIL, f"The file cannot be opened: {exc}."
        return c
    finally:
        fitz.TOOLS.mupdf_display_errors(True)
    if pages == 0 or truncated or repaired:
        c.status = Status.FAIL
        c.message = ("The file appears truncated or damaged"
                     + (" (no end-of-file marker)" if truncated else "")
                     + ". Re-create the PDF from the original document and "
                     "confirm it opens before uploading.")
    else:
        c.message = f"Opens normally; {pages} page(s)."
    return c


def _check_security(doc) -> FilingCheck:
    c = FilingCheck("DR-002", "No password or security restrictions",
                    "Filing Format Errors guide", Status.PASS,
                    message="No security settings.")
    if doc.needs_pass:
        c.status = Status.FAIL
        c.message = "The PDF requires a password to open."
    elif doc.metadata and doc.metadata.get("encryption"):
        c.status = Status.FAIL
        c.message = ("The PDF is secured (encrypted with permission "
                     "restrictions), which prevents e-filing conversion.")
        c.details = f"Encryption: {doc.metadata['encryption']}"
    if c.failed:
        c.message += " Save a copy with all security removed."
    return c


# ---------------------------------------------------------------------------
# Page geometry
# ---------------------------------------------------------------------------

def _portrait_size(page) -> tuple[float, float]:
    w, h = page.rect.width, page.rect.height   # rect already reflects /Rotate
    return (min(w, h), max(w, h))


def _near(a, b) -> bool:
    return all(abs(x - y) <= SIZE_TOLERANCE_PT for x, y in zip(a, b))


def _check_page_size(doc) -> FilingCheck:
    c = FilingCheck("DR-003", "Pages are 8.5 x 11 inches",
                    "Filing Format Errors guide", Status.PASS,
                    message="All pages are letter size.")
    a4, other = [], []
    for i, page in enumerate(doc, 1):
        size = _portrait_size(page)
        if _near(size, LETTER):
            continue
        (a4 if _near(size, A4) else other).append((i, size))
    if other:
        c.status, c.level = Status.FAIL, Level.FIX
        i, (w, h) = other[0]
        c.message = (f"{len(other)} page(s) are not 8.5 x 11; page {i} is "
                     f"{w / 72:.2f} x {h / 72:.2f} in.")
        c.pages = [i for i, _ in other]
    elif a4:
        c.status, c.level = Status.FAIL, Level.MAY
        c.message = (f"{len(a4)} page(s) are A4 (8.27 x 11.69 in), not 8.5 x "
                     "11.")
        c.pages = [i for i, _ in a4]
    return c


def _check_orientation(doc) -> FilingCheck:
    c = FilingCheck("DR-004", "Pages are portrait", "Filing Format Errors guide",
                    Status.PASS, message="All pages are portrait.")
    land = [i for i, p in enumerate(doc, 1) if p.rect.width > p.rect.height]
    if land:
        c.status, c.level, c.pages = Status.FAIL, Level.MAY, land
        c.message = (f"Landscape page(s): {_pagelist(land)}. The portal "
                     "expects portrait; rotate the content or the page.")
    return c


# ---------------------------------------------------------------------------
# Color
# ---------------------------------------------------------------------------

def _spread255(color) -> int:
    """Channel spread of a PyMuPDF color tuple (0-1 floats) or sRGB int."""
    if color is None:
        return 0
    if isinstance(color, int):
        rgb = ((color >> 16) & 255, (color >> 8) & 255, color & 255)
    elif len(color) == 3:
        rgb = tuple(round(v * 255) for v in color)
    elif len(color) == 4:   # CMYK: neutral when C, M, Y are equal
        return round((max(color[:3]) - min(color[:3])) * 255)
    else:                   # gray
        return 0
    return max(rgb) - min(rgb)


def _rect_sqin(r) -> float:
    return (r.width / 72) * (r.height / 72)


def _image_color_stats(doc, xref) -> Optional[tuple[float, float]]:
    """(strong fraction, faint fraction) of sampled pixels, or None if the
    image is single-channel (gray or bitonal), which is black and white."""
    try:
        pm = fitz.Pixmap(doc, xref)
    except Exception:
        return None
    if pm.n - pm.alpha < 3:
        return None
    if pm.colorspace and pm.colorspace.n != 3:
        pm = fitz.Pixmap(fitz.csRGB, pm)
    s, n = pm.samples, pm.n
    total = pm.width * pm.height
    step = max(1, total // 40000)   # about 40k samples per image
    strong = faint = count = 0
    for i in range(0, total, step):
        o = i * n
        px = s[o:o + 3]
        spread = max(px) - min(px)
        count += 1
        if spread >= STRONG_SPREAD:
            strong += 1
        if spread >= FAINT_SPREAD:
            faint += 1
    return strong / count, faint / count


def _check_color(doc) -> list[FilingCheck]:
    fix: list[tuple[int, str]] = []
    may: list[tuple[int, str]] = []
    seen_images: dict[int, Optional[tuple[float, float]]] = {}

    for pno, page in enumerate(doc, 1):
        links = [fitz.Rect(l["from"]) for l in page.get_links()
                 if l.get("uri")]

        # Text.
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                for sp in ln["spans"]:
                    if not sp["text"].strip():
                        continue
                    if _spread255(sp["color"]) < STRONG_SPREAD:
                        continue
                    r = fitz.Rect(sp["bbox"])
                    snippet = sp["text"].strip()[:40]
                    if any(r.intersects(lr) for lr in links):
                        may.append((pno, f"hyperlink text in color: "
                                         f"“{snippet}”"))
                    elif _spread255(sp["color"]) >= CONSPICUOUS_TEXT_SPREAD:
                        fix.append((pno, f"colored text: “{snippet}”"))
                    else:
                        may.append((pno, f"muted colored text (a word-"
                                         f"processor heading style?): "
                                         f"“{snippet}”"))

        # Vector fills and strokes.
        for d in page.get_drawings():
            fill_c = _spread255(d.get("fill")) >= STRONG_SPREAD
            stroke_c = _spread255(d.get("color")) >= STRONG_SPREAD
            r = d["rect"]
            if fill_c and min(r.width, r.height) >= SHADING_MIN_PT:
                fix.append((pno, "colored shading or highlighting"))
            elif stroke_c or fill_c:
                may.append((pno, "colored line or rule"))

        # Annotations: highlighting a reviewer left in is the common case.
        for a in page.annots() or []:
            kind = a.type[1]
            if kind in ("Link", "Popup", "Widget"):
                continue
            cols = a.colors or {}
            if kind == "Highlight" or any(_spread255(cols.get(k)) >= STRONG_SPREAD
                                          for k in ("stroke", "fill")):
                fix.append((pno, f"{kind.lower()} annotation"))

        # Images.
        for img in page.get_images(full=True):
            xref = img[0]
            if xref not in seen_images:
                seen_images[xref] = _image_color_stats(doc, xref)
            stats = seen_images[xref]
            if stats is None:
                continue
            strong, faint = stats
            rects = page.get_image_rects(xref) or [fitz.Rect()]
            area = max(_rect_sqin(r) for r in rects)
            if strong >= STRONG_PIXEL_FRACTION:
                if area < SMALL_IMAGE_SQIN:
                    may.append((pno, f"small color image ({area:.1f} sq in; a "
                                     "logo or seal?)"))
                else:
                    fix.append((pno, f"color image ({area:.1f} sq in)"))
            elif faint >= TINT_PIXEL_FRACTION:
                may.append((pno, "image with a color tint (a scanner set to "
                                 "color mode?)"))

    out = []
    c = FilingCheck("DR-005", "Black and white: no color content",
                    "App. K(c)(4)", Status.PASS,
                    message="No color found.")
    if fix:
        c.status, c.level = Status.FAIL, Level.FIX
        c.pages = sorted({p for p, _ in fix})
        c.message = (f"Color on page(s) {_pagelist(c.pages)}: "
                     + _summarize(fix)
                     + ". Convert to black and white before filing. If color "
                     "is needed for legibility, Rule 3.5(a)(4) allows filing "
                     "it on paper.")
    out.append(c)
    m = FilingCheck("DR-006", "Minor color (links, logos, tints)",
                    "App. K(c)(4)", Status.PASS,
                    message="No minor color found.")
    if may:
        m.status, m.level = Status.FAIL, Level.MAY
        m.pages = sorted({p for p, _ in may})
        m.message = (f"Page(s) {_pagelist(m.pages)}: " + _summarize(may)
                     + ". Appendix K requires black and white; printing to PDF "
                     "in grayscale removes these.")
    out.append(m)
    return out


# ---------------------------------------------------------------------------
# Images: black blocks and scan resolution
# ---------------------------------------------------------------------------

def _check_black_images(doc) -> FilingCheck:
    c = FilingCheck("DR-007", "No all-black images",
                    "App. K(c)(4); Filing Format Errors guide", Status.PASS,
                    message="No all-black images.")
    hits = []
    for pno, page in enumerate(doc, 1):
        for img in page.get_images(full=True):
            rects = page.get_image_rects(img[0])
            if not rects or max(_rect_sqin(r) for r in rects) < BLACK_MIN_SQIN:
                continue
            try:
                pm = fitz.Pixmap(doc, img[0])
                if pm.colorspace and pm.colorspace.n != 1:
                    pm = fitz.Pixmap(fitz.csGRAY, pm)
            except Exception:
                continue
            s = pm.samples
            step = max(1, len(s) // 20000)
            vals = s[::step]
            if vals and sum(v < BLACK_LUMA for v in vals) / len(vals) >= BLACK_FRACTION:
                hits.append(pno)
    if hits:
        c.status, c.level, c.pages = Status.FAIL, Level.FIX, sorted(set(hits))
        c.message = (f"Large solid-black image on page(s) {_pagelist(c.pages)}"
                     " — usually a photo or chart that did not convert. "
                     "Replace it with a legible grayscale copy.")
    return c


def _scan_images(page):
    """(image xref, placement rect) for images covering most of the page."""
    page_area = page.rect.width * page.rect.height
    for img in page.get_images(full=True):
        for r in page.get_image_rects(img[0]):
            if r.width * r.height >= SCAN_PAGE_COVERAGE * page_area:
                yield img, r


def _check_scan_resolution(doc) -> FilingCheck:
    c = FilingCheck("DR-008", "Scans are higher than 200 DPI",
                    "Filing Format Errors guide", Status.PASS,
                    message="No scanned pages.")
    low, edge, found = [], [], []
    for pno, page in enumerate(doc, 1):
        for img, r in _scan_images(page):
            w_px, h_px = img[2], img[3]
            dpi = min(w_px / (r.width / 72), h_px / (r.height / 72))
            found.append((pno, dpi))
            if dpi < MIN_SCAN_DPI - DPI_TOLERANCE:
                low.append((pno, dpi))
            elif dpi <= MIN_SCAN_DPI + DPI_TOLERANCE:
                edge.append((pno, dpi))
    if low:
        c.status, c.level = Status.FAIL, Level.FIX
        c.pages = [p for p, _ in low]
        c.message = (f"Scanned page(s) {_pagelist(c.pages)} at about "
                     f"{min(d for _, d in low):.0f} DPI; the portal requires "
                     "higher than 200. Rescan at 300 DPI.")
    elif edge:
        c.status, c.level = Status.FAIL, Level.MAY
        c.pages = [p for p, _ in edge]
        c.message = (f"Scanned page(s) {_pagelist(c.pages)} at 200 DPI; the "
                     "guide says higher than 200. Rescan at 300 DPI to be "
                     "safe.")
    elif found:
        c.message = (f"{len(found)} scanned page(s), lowest about "
                     f"{min(d for _, d in found):.0f} DPI.")
    return c


def _check_text_layer(doc) -> FilingCheck:
    c = FilingCheck("DR-009", "Text can be read from every page",
                    "App. K(c)(4), (c)(11)", Status.PASS,
                    message="Every page has a text layer.")
    blind = [pno for pno, page in enumerate(doc, 1)
             if not page.get_text().strip() and page.get_images()]
    if blind:
        c.status = Status.UNDETERMINED
        c.pages = blind
        c.message = (f"Page(s) {_pagelist(blind)} are images with no text "
                     "layer, so paragraph numbering, the case number, and the "
                     "signature block there could not be checked. Check them "
                     "by eye, or file from the word processor instead of a "
                     "scan.")
    return c


# ---------------------------------------------------------------------------
# Links, page sequence, fonts, OCR
# ---------------------------------------------------------------------------

def _check_links(doc) -> FilingCheck:
    c = FilingCheck("DR-010", "No external links", "Filing Format Errors guide",
                    Status.PASS, message="No external links.")
    web, mail = [], []
    for pno, page in enumerate(doc, 1):
        for l in page.get_links():
            uri = (l.get("uri") or "").lower()
            if uri.startswith("mailto:"):
                mail.append(pno)
            elif uri or l.get("kind") == getattr(fitz, "LINK_LAUNCH", 3):
                web.append(pno)
    if web:
        c.status, c.level, c.pages = Status.FAIL, Level.MAY, sorted(set(web))
        c.message = (f"External link(s) on page(s) {_pagelist(c.pages)}. The "
                     "guide asks filers to remove external references; the "
                     "text can stay, the live link should not.")
    elif mail:
        c.status, c.level, c.pages = Status.FAIL, Level.INFO, sorted(set(mail))
        c.message = ("E-mail address(es) are live mailto: links (word "
                     "processors add these automatically). Probably harmless.")
    return c


_ROMAN = re.compile(r"^[ivxlcdm]+$", re.I)


def _check_page_sequence(doc) -> FilingCheck:
    """Printed page numbers must run in order with none missing.

    On a page with a real text layer, a printed number is a fact about the
    document. On an OCR'd scan it is a guess about pixels: filed briefs in
    test-data/ read a "9" as "4" and a "3" as "8". So on OCR pages only, a
    number that disagrees with the offset (printed minus physical page) most
    pages share is set aside as unreadable rather than reported as a
    sequence error.
    """
    from collections import Counter

    from core.pdf_extract import _detect_page_number

    c = FilingCheck("DR-011", "All pages present and in order",
                    "App. K(c)(10)", Status.PASS)
    ocr = set(_ocr_pages(doc))
    nums: list[tuple[int, int]] = []   # (physical page, printed arabic number)
    for pno, page in enumerate(doc, 1):
        blocks = page.get_text("dict")["blocks"]
        found, value, _ = _detect_page_number(blocks, page.rect,
                                              page.get_text(), pno - 1)
        if found and value and value.isdigit():
            nums.append((pno, int(value)))
    unreadable = []
    if nums and ocr:
        offset = Counter(n - p for p, n in nums).most_common(1)[0][0]
        unreadable = [p for p, n in nums if p in ocr and n - p != offset]
        nums = [(p, n) for p, n in nums if p not in unreadable]
    if len(nums) < 2:
        c.message = "Too few printed page numbers to check the sequence."
        return c
    problems = []
    for (p0, n0), (p1, n1) in zip(nums, nums[1:]):
        expected = n0 + (p1 - p0)
        if n1 == 1:      # numbering restarts (front matter, attachment)
            continue
        if n1 < n0:
            problems.append(f"page {n1} follows page {n0}")
        elif n1 > expected:
            missing = ", ".join(str(k) for k in range(expected, n1))
            problems.append(f"page(s) {missing} missing after page {n0}")
    note = (f" Printed numbers on scanned page(s) {_pagelist(unreadable)} "
            "could not be read reliably and were skipped." if unreadable else "")
    if problems:
        c.status, c.level = Status.FAIL, Level.FIX
        c.message = ("Printed page numbers are out of sequence: "
                     + "; ".join(problems) + "." + note)
    else:
        c.message = "Printed page numbers run in order." + note
    return c


def _check_fonts(doc) -> FilingCheck:
    c = FilingCheck("DR-012", "Font types", "Filing Format Errors guide (2011)",
                    Status.PASS, message="No CID or Type 3 fonts.")
    kinds = {}
    for page in doc:
        for f in page.get_fonts(full=True):
            if f[2] in ("Type0", "Type3"):
                kinds.setdefault(f[2], f[3])
    if kinds:
        c.status, c.level = Status.FAIL, Level.INFO
        c.message = ("The PDF uses " + " and ".join(
            "CID (Type 0)" if k == "Type0" else "Type 3" for k in sorted(kinds))
            + " fonts. A 2011 court guide lists these as a cause of format "
            "errors, but almost every modern word processor produces them; "
            "act on this only if the portal reports a format error.")
    return c


def _ocr_pages(doc) -> list[int]:
    """Pages whose text is mostly invisible (render mode 3): a scan with an
    OCR layer. Same test and threshold as the concealed-text scan."""
    from core.hidden_text import OCR_LAYER_PAGE_FRACTION

    pages = []
    for pno, page in enumerate(doc, 1):
        traces = page.get_texttrace()
        if traces and (sum(t.get("type") == 3 for t in traces) / len(traces)
                       >= OCR_LAYER_PAGE_FRACTION):
            pages.append(pno)
    return pages


def _check_ocr(doc) -> FilingCheck:
    c = FilingCheck("DR-013", "OCR text layer", "Filing Format Errors guide (2011)",
                    Status.PASS, message="No OCR layer.")
    pages = _ocr_pages(doc)
    if pages:
        c.status, c.level, c.pages = Status.FAIL, Level.INFO, pages
        c.message = (f"Page(s) {_pagelist(pages)} are scans with an OCR text "
                     "layer. The 2011 guide links OCR to format errors through "
                     "file size; act on this only if the portal reports one.")
    return c


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _pagelist(pages: list[int]) -> str:
    pages = sorted(set(pages))
    if len(pages) > 8:
        return ", ".join(map(str, pages[:8])) + f", and {len(pages) - 8} more"
    return ", ".join(map(str, pages))


def _summarize(items: list[tuple[int, str]], limit: int = 4) -> str:
    seen = []
    for _, what in items:
        if what not in seen:
            seen.append(what)
    out = "; ".join(seen[:limit])
    return out + (f"; and {len(seen) - limit} more" if len(seen) > limit else "")
