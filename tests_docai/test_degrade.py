"""
Rasterising, seeded degradation and image-only PDFs. Offline; needs fpdf2,
pypdfium2 and Pillow (requirements-docai.txt).

Each damage step is tested on its own against an image where its effect is
unmistakable, so a step that is dropped or applied the wrong way round fails here
and not only when someone looks at a scan.
"""

from __future__ import annotations

import io
import sys
from dataclasses import fields, replace
from pathlib import Path

import pytest

pytest.importorskip("fpdf")
pdfium = pytest.importorskip("pypdfium2")
pytest.importorskip("PIL")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from fpdf import FPDF  # noqa: E402
from PIL import Image, ImageChops, ImageDraw, ImageStat  # noqa: E402

from docai.degrade import (  # noqa: E402
    BLUR_RANGE,
    DRIFT_RANGE,
    EDGES,
    JPEG_QUALITY_RANGE,
    NOISE_RANGE,
    RASTER_DPI,
    ROTATION_MAX_DEG,
    Degradation,
    degrade,
    draw_degradation,
    image_only_pdf,
    jpeg_bytes,
    rasterise,
)
from docai.render import statement_pdf  # noqa: E402

NEUTRAL = Degradation(seed=1, rotation_deg=0.0, drift_strength=0.0, drift_edge="left",
                      blur_radius=0.0, noise_amplitude=0, jpeg_quality=95)


def striped_page(width: int = 600, height: int = 420) -> Image.Image:
    """White, with a black rule across the middle and a black bar down the left."""
    page = Image.new("L", (width, height), 255)
    draw = ImageDraw.Draw(page)
    draw.line([(40, height // 2), (width - 40, height // 2)], fill=0, width=3)
    draw.rectangle([10, 10, 22, height - 10], fill=0)
    return page


def white(width: int = 600, height: int = 420) -> Image.Image:
    return Image.new("L", (width, height), 255)


def rule_row(page: Image.Image, x: int) -> int:
    """The row of the darkest pixel in column x: where the horizontal rule is there."""
    column = [page.getpixel((x, y)) for y in range(page.height)]
    return column.index(min(column))


def pdf_text_chars(pdf: bytes) -> int:
    document = pdfium.PdfDocument(pdf)
    try:
        return document[0].get_textpage().count_chars()
    finally:
        document.close()


# --- the parameters ---------------------------------------------------------

def test_the_same_seed_draws_the_same_damage_and_other_seeds_differ():
    assert draw_degradation(2026) == draw_degradation(2026)
    assert len({draw_degradation(s) for s in range(50)}) == 50


def test_drawn_parameters_stay_in_range_and_are_rounded():
    draws = [draw_degradation(s) for s in range(500)]
    for d in draws:
        assert abs(d.rotation_deg) <= ROTATION_MAX_DEG
        assert DRIFT_RANGE[0] <= d.drift_strength <= DRIFT_RANGE[1]
        assert BLUR_RANGE[0] <= d.blur_radius <= BLUR_RANGE[1]
        assert NOISE_RANGE[0] <= d.noise_amplitude <= NOISE_RANGE[1]
        assert JPEG_QUALITY_RANGE[0] <= d.jpeg_quality <= JPEG_QUALITY_RANGE[1]
        assert d.drift_edge in EDGES
        for value in (d.rotation_deg, d.drift_strength, d.blur_radius):
            assert round(value, 2) == value
    assert {d.drift_edge for d in draws} == set(EDGES)
    assert min(d.rotation_deg for d in draws) < -1.0 < 1.0 < max(d.rotation_deg for d in draws)


def test_a_known_seed_draws_the_recorded_damage():
    # The seed of seed7_hi_scanned and the damage its key records. Pinned so the draw
    # order and ranges cannot change unnoticed: every scanned key depends on them.
    assert draw_degradation(4228794129) == Degradation(
        seed=4228794129, rotation_deg=-0.49, drift_strength=0.16, drift_edge="left",
        blur_radius=1.03, noise_amplitude=47, jpeg_quality=46)


def test_the_recorded_fields_are_the_whole_recipe():
    assert [f.name for f in fields(Degradation)] == [
        "seed", "rotation_deg", "drift_strength", "drift_edge",
        "blur_radius", "noise_amplitude", "jpeg_quality"]


# --- each damage step -------------------------------------------------------

def test_neutral_damage_changes_nothing():
    page = striped_page()
    assert ImageChops.difference(degrade(page, NEUTRAL), page).getbbox() is None


def test_degrade_is_deterministic_and_keeps_the_size():
    damage = draw_degradation(7)
    first, second = degrade(striped_page(), damage), degrade(striped_page(), damage)
    assert first.size == striped_page().size and first.mode == "L"
    assert first.tobytes() == second.tobytes()


def test_positive_rotation_turns_the_page_counter_clockwise():
    page = striped_page()
    left, right = 100, 500
    assert rule_row(page, left) == rule_row(page, right)
    turned = degrade(page, replace(NEUTRAL, rotation_deg=2.0))
    assert rule_row(turned, right) < rule_row(turned, left)       # right end rises
    turned = degrade(page, replace(NEUTRAL, rotation_deg=-2.0))
    assert rule_row(turned, right) > rule_row(turned, left)


def test_rotation_leaves_white_corners_not_black():
    corner = degrade(striped_page(), replace(NEUTRAL, rotation_deg=1.5)).getpixel((599, 0))
    assert corner == 255


@pytest.mark.parametrize("edge, opposite", [("left", "right"), ("right", "left"),
                                             ("top", "bottom"), ("bottom", "top")])
def test_light_drift_darkens_the_chosen_edge(edge, opposite):
    lit = degrade(white(), replace(NEUTRAL, drift_strength=0.2, drift_edge=edge))
    width, height = lit.size

    def strip(side: str) -> float:
        box = {"left": (0, 0, 30, height), "right": (width - 30, 0, width, height),
               "top": (0, 0, width, 21), "bottom": (0, height - 21, width, height)}[side]
        return ImageStat.Stat(lit.crop(box)).mean[0]

    assert strip(edge) < strip(opposite) - 30      # strength 0.2 of 255 is about 51 levels
    assert strip(opposite) > 245                   # the lit side stays close to paper white


def test_blur_softens_a_hairline():
    hairline = Image.new("L", (200, 100), 255)
    ImageDraw.Draw(hairline).line([(0, 50), (199, 50)], fill=0, width=1)
    blurred = degrade(hairline, replace(NEUTRAL, blur_radius=1.0))
    assert hairline.getextrema()[0] == 0
    assert blurred.getextrema()[0] > 60             # the core is no longer black
    assert blurred.getpixel((100, 48)) < 255        # and the ink has spread to its neighbours


def test_noise_has_the_stated_amplitude_and_is_seeded():
    grey = Image.new("L", (400, 300), 128)
    noisy = degrade(grey, replace(NEUTRAL, noise_amplitude=40))
    stat = ImageStat.Stat(noisy)
    assert abs(stat.mean[0] - 128) < 1.5            # centred: it does not lighten or darken
    assert 9.5 < stat.stddev[0] < 13.5              # uniform over 40 levels: 40 / sqrt(12) = 11.5
    low, high = noisy.getextrema()
    assert low >= 108 and high <= 148
    other_seed = degrade(grey, replace(NEUTRAL, noise_amplitude=40, seed=2))
    assert noisy.tobytes() != other_seed.tobytes()


# --- rasterising ------------------------------------------------------------

def test_rasterise_gives_grayscale_at_the_requested_resolution(make_rows):
    pdf = statement_pdf(make_rows(25_000_000, [(100_000, None, 0)]), "en", opening_paise=25_000_000)
    page = rasterise(pdf)
    assert page.mode == "L"
    assert abs(page.width - 297 / 25.4 * RASTER_DPI) <= 1      # A4 landscape
    assert abs(page.height - 210 / 25.4 * RASTER_DPI) <= 1
    assert rasterise(pdf, dpi=75).width < page.width


def test_rasterise_refuses_a_pdf_with_more_than_one_page():
    pdf = FPDF()
    pdf.add_page()
    pdf.add_page()
    with pytest.raises(ValueError, match="one-page"):
        rasterise(bytes(pdf.output()))


# --- image-only PDFs --------------------------------------------------------

def test_a_clean_page_is_stored_as_a_lossless_image_with_no_text():
    page = striped_page(1754, 1240)
    pdf = image_only_pdf(page)
    assert pdf_text_chars(pdf) == 0
    assert b"/Font" not in pdf and b"/DCTDecode" not in pdf and b"/FlateDecode" in pdf
    back = rasterise(pdf)        # the A4 page is 595.28 pt tall, so pdfium may add a pixel
    assert abs(back.width - page.width) <= 1 and abs(back.height - page.height) <= 1
    assert ImageStat.Stat(ImageChops.difference(back.resize(page.size), page)).mean[0] < 3


def test_a_scanned_page_embeds_the_chosen_jpeg_unchanged():
    page = striped_page(1754, 1240)
    data = jpeg_bytes(degrade(page, draw_degradation(3)), 45)
    pdf = image_only_pdf(data)
    assert data in pdf and b"/DCTDecode" in pdf and b"/Font" not in pdf
    assert pdf_text_chars(pdf) == 0


def test_jpeg_quality_is_the_one_asked_for():
    page = striped_page()
    low, high = jpeg_bytes(page, 40), jpeg_bytes(page, 90)

    def quantisation_total(data: bytes) -> int:
        return sum(Image.open(io.BytesIO(data)).quantization[0])

    assert quantisation_total(low) > quantisation_total(high)    # a coarser table
    assert len(low) < len(high)
    assert Image.open(io.BytesIO(low)).mode == "L"


def test_image_only_pdfs_are_deterministic():
    page = striped_page(300, 210)
    assert image_only_pdf(page) == image_only_pdf(page)
    data = jpeg_bytes(page, 45)
    assert image_only_pdf(data) == image_only_pdf(data)
