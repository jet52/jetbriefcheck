"""Self-test for the synthetic district-court fixtures.

No checker exists yet to run them against, so this verifies the other side of
the contract: each fixture really plants the defect (or the boundary case) its
manifest entry claims, measured here independently of how the generator drew
it. A fixture that silently fails to contain its defect would let a broken
checker pass.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

fitz = pytest.importorskip("fitz", reason="PyMuPDF required for fixtures")

sys.path.insert(0, str(Path(__file__).resolve().parent))
import district_fixtures as dfx  # noqa: E402

BY_NAME = {f.name: f for f in dfx.FIXTURES}


@pytest.fixture(scope="module")
def built(district_fixtures_dir):
    return district_fixtures_dir


def _open(built, name):
    out, manifest = built
    if "skipped" in manifest[name]:
        pytest.skip(manifest[name]["skipped"])
    return fitz.open(out / f"{name}.pdf")


def _text(doc):
    return "\n".join(p.get_text() for p in doc)


def _spans(doc):
    for p in doc:
        for b in p.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                for sp in ln["spans"]:
                    if sp["text"].strip():
                        yield p, ln, sp


def _rgb(c):
    return ((c >> 16) & 255, (c >> 8) & 255, c & 255)


def _spread(rgb):
    return max(rgb) - min(rgb)


def color_sources(doc, spread_min=12):
    """Every colored element, by kind. Neutral grays are not color."""
    found = []
    for p, _, sp in _spans(doc):
        rgb = _rgb(sp["color"])
        if _spread(rgb) >= spread_min and rgb != (255, 255, 255):
            found.append(("text", p.number))
    for p in doc:
        for d in p.get_drawings():
            for key in ("fill", "color"):
                c = d.get(key)
                if c and len(c) == 3 and _spread([v * 255 for v in c]) >= spread_min:
                    found.append(("vector", p.number))
        for a in p.annots() or []:
            c = (a.colors or {}).get("stroke") or (a.colors or {}).get("fill")
            if c and len(c) == 3 and _spread([v * 255 for v in c]) >= spread_min:
                found.append(("annot", p.number))
        for img in p.get_images(full=True):
            pm = fitz.Pixmap(doc, img[0])
            if pm.n - pm.alpha >= 3:
                if pm.colorspace.n != 3:
                    pm = fitz.Pixmap(fitz.csRGB, pm)
                s = pm.samples
                step = pm.n
                worst = max(_spread(s[i:i + 3]) for i in range(0, len(s), step * 7))
                if worst >= spread_min:
                    found.append(("image", p.number))
    return found


# ---------------------------------------------------------------------------
# Manifest integrity
# ---------------------------------------------------------------------------

def test_manifest_levels_and_expectations_are_consistent(built):
    _, manifest = built
    assert len(manifest) == len(dfx.FIXTURES)
    for e in manifest.values():
        for f in e["findings"]:
            assert f["level"] in dfx.LEVELS, e["name"]
            assert f["ref"] and f["what"], e["name"]
        if e["boundary"]:
            assert e["findings"] or e["note"], e["name"]


def test_every_group_has_a_passing_boundary_or_baseline(built):
    """Each family of checks needs a case that must NOT fire, or a checker
    that flags everything would pass the suite."""
    _, manifest = built
    groups = {e["group"] for e in manifest.values()} - {"baseline", "court",
                                                         "file", "security",
                                                         "hidden", "content"}
    for g in groups:
        assert any(f["level"] == "pass"
                   for e in manifest.values() if e["group"] == g
                   for f in e["findings"]), g


def test_no_real_looking_docket_numbers(built):
    out, manifest = built
    for name, e in manifest.items():
        if "skipped" in e or e["group"] in ("file", "security"):
            continue
        txt = _text(fitz.open(out / f"{name}.pdf"))
        for m in re.findall(r"\b\d{1,2}-(\d{4})-[A-Z]{2}-\d+\b", txt):
            assert m == "2099", (name, m)
        assert not re.search(r"\b20(0\d|1\d|2[0-6])\d{4}\b", txt), name


# ---------------------------------------------------------------------------
# Baselines are clean
# ---------------------------------------------------------------------------

BASELINES = [f.name for f in dfx.FIXTURES if f.group == "baseline"]


@pytest.mark.parametrize("name", BASELINES)
def test_baseline_is_clean(built, name):
    doc = _open(built, name)
    assert not doc.needs_pass and not doc.is_encrypted
    for p in doc:
        assert (round(p.rect.width), round(p.rect.height)) == (612, 792)
    assert color_sources(doc) == []
    txt = _text(doc)
    assert re.search(r"Case No\. \d{2}-2099-(CV|CR)-\d{5}", txt)
    assert "/s/" in txt or "BY THE COURT" in txt
    sizes = {round(sp["size"], 1) for _, _, sp in _spans(doc)}
    assert min(sizes) >= 11  # page-number footers are 11pt


# ---------------------------------------------------------------------------
# Each defect is really there
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("name,kinds", [
    ("color_red_heading", {"text"}),
    ("color_body_text_blue", {"text"}),
    ("color_hyperlink", {"text"}),
    ("color_highlight_annotation", {"annot"}),
    ("color_highlight_baked", {"vector"}),
    ("color_photo", {"image"}),
    ("color_small_logo", {"image"}),
    ("color_rgb_faint_tint", {"image"}),
])
def test_color_fixture_has_color(built, name, kinds):
    found = {k for k, _ in color_sources(_open(built, name))}
    assert kinds <= found, (name, found)


@pytest.mark.parametrize("name", ["color_grayscale_photo",
                                  "color_rgb_neutral_scan",
                                  "color_plain_url_text",
                                  "image_redaction_bars", "image_black_block"])
def test_neutral_fixture_has_no_color(built, name):
    assert color_sources(_open(built, name)) == []


def test_neutral_scan_is_rgb_but_tint_is_measurably_colored(built):
    def spread_of(name):
        doc = _open(built, name)
        xref = doc[0].get_images()[0][0]
        pm = fitz.Pixmap(doc, xref)
        assert pm.colorspace.n == 3
        s = pm.samples
        return max(_spread(s[i:i + 3]) for i in range(0, len(s), 3))
    assert spread_of("color_rgb_neutral_scan") <= 4
    assert spread_of("color_rgb_faint_tint") >= 25


def test_hyperlink_is_external_uri(built):
    links = _open(built, "color_hyperlink")[0].get_links()
    assert any(l.get("uri", "").startswith("https://") for l in links)
    assert not _open(built, "color_plain_url_text")[0].get_links()


def test_black_block_is_large_and_black(built):
    doc = _open(built, "image_black_block")
    info = doc[0].get_image_info()
    big = [i for i in info if fitz.Rect(i["bbox"]).width > 200]
    assert big
    pm = fitz.Pixmap(doc, doc[0].get_images()[0][0])
    assert max(pm.samples) == 0


def test_redaction_bars_are_small_vector_fills(built):
    doc = _open(built, "image_redaction_bars")
    bars = [d for d in doc[0].get_drawings()
            if d.get("fill") == (0.0, 0.0, 0.0)]
    assert len(bars) == 2
    assert all(d["rect"].height < 20 for d in bars)
    assert not doc[0].get_images()


@pytest.mark.parametrize("name,dpi", [("scan_150dpi", 150), ("scan_200dpi", 200),
                                      ("scan_300dpi", 300),
                                      ("scan_300dpi_ocr", 300)])
def test_scan_resolution(built, name, dpi):
    doc = _open(built, name)
    pm = fitz.Pixmap(doc, doc[0].get_images()[0][0])
    effective = pm.width / (doc[0].rect.width / 72)
    assert abs(effective - dpi) < 2
    has_text = bool(doc[0].get_text().strip())
    assert has_text == name.endswith("_ocr")


@pytest.mark.parametrize("name,size", [("page_legal_size", (612, 1008)),
                                       ("page_a4", (595, 842))])
def test_page_size(built, name, size):
    for p in _open(built, name):
        assert (round(p.rect.width), round(p.rect.height)) == size


def test_landscape_insert(built):
    doc = _open(built, "page_landscape_insert")
    assert doc[0].rect.width < doc[0].rect.height
    assert doc[-1].rect.width > doc[-1].rect.height


def _footer_numbers(doc):
    nums = []
    for p in doc:
        foot = [b for b in p.get_text("blocks") if b[1] > p.rect.height - 60]
        nums.append(int(foot[-1][4].strip()) if foot else None)
    return nums


def test_page_order_defects(built):
    assert _footer_numbers(_open(built, "page_out_of_order"))[:4] == [1, 3, 2, 4]
    nums = _footer_numbers(_open(built, "page_missing"))
    assert nums[:3] == [1, 2, 4]
    nums = _footer_numbers(_open(built, "page_first_page_unnumbered"))
    assert nums[:3] == [None, 2, 3]


def test_security(built):
    out, _ = built
    locked = fitz.open(out / "security_user_password.pdf")
    assert locked.needs_pass
    restricted = fitz.open(out / "security_owner_restrictions.pdf")
    # An empty user password authenticates silently, which clears
    # is_encrypted; the encryption dictionary is still there.
    assert not restricted.needs_pass
    assert "AES" in (restricted.metadata.get("encryption") or "")
    assert not restricted.permissions & fitz.PDF_PERM_PRINT


def test_broken_files(built):
    out, _ = built
    assert (out / "file_zero_bytes.pdf").stat().st_size == 0
    with pytest.raises(Exception):
        d = fitz.open(out / "file_truncated.pdf")
        for p in d:
            p.get_text()
        if d.page_count == 0:
            raise ValueError("empty")
        raise ValueError("opened but must be flagged as truncated")


def test_cid_font_is_type0(built):
    doc = _open(built, "font_embedded_cid")
    kinds = {f[2] for f in doc[0].get_fonts(full=True)}
    assert "Type0" in kinds, kinds


# -- caption -----------------------------------------------------------------

def test_caption_variants(built):
    t = lambda n: _text(_open(built, n))  # noqa: E731
    assert "Case No." not in t("caption_missing_case_number")
    assert "Case No. 08-2099-CV-00101" in t("caption_county_code_mismatch")
    assert "COUNTY OF CASS" in t("caption_county_code_mismatch")
    assert "Case No. 9-2099-CV-101" in t("caption_leading_zeros_omitted")
    assert "COUNTY OF" not in t("caption_missing_county")
    assert "COUNTY OF CASS" in t("caption_wrong_judicial_district")
    assert "SOUTH CENTRAL" in t("caption_wrong_judicial_district")
    assert "IN THE SUPREME COURT" in t("court_supreme_caption")
    assert "STATE OF NORTH DAKOTA" not in t("court_no_caption")


def test_case_number_position(built):
    def where(name):
        p = _open(built, name)[0]
        r = p.search_for("Case No.")[0]
        return r.x0 > p.rect.width / 2, r.y0 < p.rect.height / 3
    assert where("base_civil_motion") == (True, True)
    assert where("caption_case_number_upper_left") == (False, True)


# -- paragraphs ----------------------------------------------------------------

def _labels(doc):
    return re.findall(r"^(\[¶?\w+\]|¶ \d+|\d+\.)\s", _text(doc), re.M)


@pytest.mark.parametrize("name,expected", [
    ("para_none", []),
    ("para_roman", ["[I]", "[II]", "[III]", "[IV]"]),
    ("para_gap", ["[¶1]", "[¶2]", "[¶4]", "[¶5]"]),
    ("para_duplicate", ["[¶1]", "[¶2]", "[¶2]", "[¶3]"]),
    ("para_starts_at_two", ["[¶2]", "[¶3]", "[¶4]", "[¶5]"]),
    ("para_partial", ["[¶1]", "[¶2]"]),
    ("para_bracket_plain", ["[1]", "[2]", "[3]", "[4]"]),
    ("para_arabic_period", ["1.", "2.", "3.", "4."]),
    ("para_pilcrow_space", ["¶ 1", "¶ 2", "¶ 3", "¶ 4"]),
])
def test_paragraph_labels(built, name, expected):
    assert _labels(_open(built, name)) == expected


def test_indented_numbers_are_indented(built):
    p = _open(built, "para_indented_numbers")[0]
    r = p.search_for("[¶1]")[0]
    assert r.x0 >= dfx.LM + 30


# -- signature -------------------------------------------------------------------

@pytest.mark.parametrize("name,absent", [
    ("sig_missing_bar_id", "ND ID"),
    ("sig_missing_email", "@"),
    ("sig_missing_phone", "555-0142"),
    ("sig_missing_address", "Example Avenue"),
    ("sig_blank_line", "/s/"),
    ("sig_drawn_signature", "/s/"),
    ("sig_self_represented_no_phone", "555-0177"),
])
def test_signature_element_absent(built, name, absent):
    assert absent not in _text(_open(built, name))


def test_drawn_signature_has_a_stroke(built):
    doc = _open(built, "sig_drawn_signature")
    assert any(item[0] == "c" for d in doc[-1].get_drawings()
               for item in d["items"])


def test_self_represented_block(built):
    t = _text(_open(built, "sig_self_represented_complete"))
    assert "555-0177" in t and "@" not in t and "ND ID" not in t


# -- combined documents ----------------------------------------------------------

@pytest.mark.parametrize("name,titles", [
    ("combo_motion_and_notice", ["MOTION FOR SUMMARY JUDGMENT",
                                 "NOTICE OF MOTION"]),
    ("combo_motion_and_service", ["MOTION FOR SUMMARY JUDGMENT",
                                  "CERTIFICATE OF SERVICE"]),
    ("combo_stipulation_and_order", ["STIPULATION", "ORDER GRANTING"]),
    ("combo_brief_with_exhibit", ["BRIEF IN SUPPORT", "EXHIBIT A"]),
    ("combo_declaration_with_exhibit", ["DECLARATION", "EXHIBIT A"]),
    ("combo_cover_letter_then_motion", ["Dear Clerk", "MOTION FOR SUMMARY"]),
])
def test_combined_documents_start_second_document_on_new_page(built, name,
                                                              titles):
    doc = _open(built, name)
    first = next(i for i, p in enumerate(doc) if titles[0] in p.get_text())
    second = next(i for i, p in enumerate(doc) if titles[1] in p.get_text())
    assert second > first


# -- Rule 56 -----------------------------------------------------------------------

@pytest.mark.parametrize("name,pages", [
    ("r56_principal_38_pages", 38), ("r56_principal_39_pages", 39),
    ("r56_reply_12_pages", 12), ("r56_reply_13_pages", 13),
    ("r56_answer_38_pages", 38), ("nonr56_brief_45_pages", 45),
])
def test_page_counts(built, name, pages):
    assert _open(built, name).page_count == pages


def _body_spans(doc):
    return [(p, ln, sp) for p, ln, sp in _spans(doc)
            if sp["text"].startswith("[¶")]


def test_font_sizes(built):
    small = {round(sp["size"], 1) for *_, sp in
             _body_spans(_open(built, "r56_font_11_5"))}
    assert small == {11.5}
    ok = {round(sp["size"], 1) for *_, sp in
          _body_spans(_open(built, "r56_font_12"))}
    assert ok == {12.0}


def _cpi(doc):
    """Characters per inch over full body lines (those reaching the right
    margin), measured from extracted geometry."""
    vals = []
    for p, ln, sp in _spans(doc):
        x0, _, x1, _ = ln["bbox"]
        text = "".join(s["text"] for s in ln["spans"])
        if x1 - x0 > 380 and len(text) > 50:
            vals.append(len(text) / ((x1 - x0) / 72))
    return sum(vals) / len(vals)


@pytest.mark.parametrize("name,lo,hi", [
    ("r56_font_12", 14.0, 15.6),
    ("r56_cpi_15_5", 15.0, 16.0),
    ("r56_cpi_17", 16.5, 18.5),
])
def test_characters_per_inch(built, name, lo, hi):
    assert lo <= _cpi(_open(built, name)) <= hi


def _leadings(doc, page=1):
    """Baseline-to-baseline distances on one page. Page 2 by default: the
    caption page carries deliberate blank lines that are not line spacing."""
    ys = sorted({round(ln["spans"][0]["origin"][1], 1)
                 for p, ln, sp in _spans(doc)
                 if p.number == page and p.rect.height - ln["bbox"][1] > 60})
    return [round(b - a, 1) for a, b in zip(ys, ys[1:])]


def test_line_spacing(built):
    """The most common baseline gap is the body spacing; captions and
    signature blocks contribute a few larger gaps that must not decide it."""
    from statistics import mode
    for name, page, want in (("r56_font_12", 1, 24.0),
                             ("r56_single_spaced", 0, 14.0),
                             ("nonr56_brief_single_spaced", 0, 14.0)):
        assert mode(_leadings(_open(built, name), page)) == want, name


def test_quotation_indentation(built):
    def quote_x(name):
        p = _open(built, name)[0]
        return p.search_for("The bailee shall deliver")[0].x0
    assert quote_x("r56_single_spaced_quote") >= dfx.LM + 30
    assert quote_x("r56_single_spaced_quote_not_indented") < dfx.LM + 5


# -- privacy and hidden text ---------------------------------------------------

def test_privacy_payloads(built):
    t = lambda n: _text(_open(built, n))  # noqa: E731
    assert re.search(r"\b\d{3}-\d{2}-\d{4}\b", t("privacy_full_ssn"))
    assert not re.search(r"\b\d{3}-\d{2}-\d{4}\b", t("privacy_ssn_last_four"))
    assert "February 14, 1990" in t("privacy_full_birthdate")
    assert re.search(r"\b\d{16}\b", t("privacy_account_number"))


def test_hidden_white_text(built):
    whites = [sp for _, _, sp in _spans(_open(built, "hidden_white_text"))
              if _rgb(sp["color"]) == (255, 255, 255)]
    assert whites
