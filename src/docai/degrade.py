"""
Turn a rendered statement into the two page images the corpus is made of.

Both conditions start from the same raster of the born-digital PDF, and both end
as image-only PDFs (no text layer, no fonts), so the only things that differ
between documents are the language and the degradation:

  clean    the raster as it is, stored losslessly
  scanned  the same raster, damaged in the order a real scan damages a page:
           skew, uneven lighting, optical blur, sensor noise, JPEG compression

Every damage parameter is drawn from the document's seed and returned as a
`Degradation`, which the answer key records, so a scan can be reproduced from the
key alone. The noise comes from `random.Random(...).randbytes`, not numpy, so the
same seed gives the same bytes on every machine with the same Pillow.
"""

from __future__ import annotations

import io
import random
from dataclasses import dataclass
from typing import Literal

import pypdfium2 as pdfium
from fpdf import FPDF
from PIL import Image, ImageChops, ImageFilter

from docai.render import PDF_CREATED

RASTER_DPI = 150
_PAGE_MM = (297.0, 210.0)   # landscape A4, the size render.py prints on
_POINTS_PER_INCH = 72

Edge = Literal["left", "right", "top", "bottom"]
EDGES: tuple[Edge, ...] = ("left", "right", "top", "bottom")

# The ranges the seed draws from. Wide enough to be a real nuisance for a reader,
# narrow enough that a person still reads every row.
ROTATION_MAX_DEG = 1.5
DRIFT_RANGE = (0.05, 0.18)     # how much darker the dim edge is than the lit one
BLUR_RANGE = (0.4, 1.1)        # Gaussian radius in pixels at 150 dpi
NOISE_RANGE = (20, 50)         # grey levels each pixel may be shifted across
JPEG_QUALITY_RANGE = (40, 50)


@dataclass(frozen=True)
class Degradation:
    """Everything applied to one scan. Floats are rounded to 2 places on draw."""

    seed: int
    rotation_deg: float       # counter-clockwise; positive turns the page left
    drift_strength: float     # 0 = even light; 0.18 = the dim edge is 18% darker
    drift_edge: Edge          # which edge is the dim one
    blur_radius: float        # Gaussian blur radius, pixels
    noise_amplitude: int      # each pixel shifts by a uniform amount in +-amplitude/2 levels
    jpeg_quality: int         # 1-95, Pillow's scale


def draw_degradation(seed: int) -> Degradation:
    """The damage for `seed`. The order of the draws is part of the contract."""
    rng = random.Random(seed)
    return Degradation(
        seed=seed,
        rotation_deg=round(rng.uniform(-ROTATION_MAX_DEG, ROTATION_MAX_DEG), 2),
        drift_strength=round(rng.uniform(*DRIFT_RANGE), 2),
        drift_edge=rng.choice(EDGES),
        blur_radius=round(rng.uniform(*BLUR_RANGE), 2),
        noise_amplitude=rng.randint(*NOISE_RANGE),
        jpeg_quality=rng.randint(*JPEG_QUALITY_RANGE),
    )


def rasterise(pdf_bytes: bytes, dpi: int = RASTER_DPI) -> Image.Image:
    """The page of a one-page PDF as an 8-bit greyscale image (statements are black on white)."""
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        if len(document) != 1:
            raise ValueError(f"expected a one-page PDF, got {len(document)} pages")
        return document[0].render(scale=dpi / _POINTS_PER_INCH).to_pil().convert("L")
    finally:
        document.close()


def _lighting(size: tuple[int, int], strength: float, dim_edge: Edge) -> Image.Image:
    """A multiplier image: 255 at the lit side, falling to 255*(1-strength) at `dim_edge`."""
    top_to_bottom = Image.linear_gradient("L")           # 0 at the top, 255 at the bottom
    table = [round(255 - strength * (255 - v)) for v in range(256)]
    dim_at_top = top_to_bottom.point(table)
    oriented = {
        "top": dim_at_top,
        "bottom": dim_at_top.transpose(Image.Transpose.FLIP_TOP_BOTTOM),
        "left": dim_at_top.transpose(Image.Transpose.ROTATE_90),
        "right": dim_at_top.transpose(Image.Transpose.ROTATE_270),
    }[dim_edge]
    return oriented.resize(size, Image.Resampling.BILINEAR)


def _noise(size: tuple[int, int], amplitude: int, seed: int) -> Image.Image:
    # A separate stream from the parameter draws, so changing one never moves the other.
    rng = random.Random(f"noise:{seed}")
    raw = Image.frombytes("L", size, rng.randbytes(size[0] * size[1]))
    return raw.point([v * amplitude // 255 for v in range(256)])


def degrade(image: Image.Image, d: Degradation) -> Image.Image:
    """Apply `d` to a greyscale page image. The result is the same size as the input."""
    page = image.rotate(d.rotation_deg, resample=Image.Resampling.BICUBIC, fillcolor=255)
    page = ImageChops.multiply(page, _lighting(page.size, d.drift_strength, d.drift_edge))
    if d.blur_radius > 0:
        page = page.filter(ImageFilter.GaussianBlur(d.blur_radius))
    return ImageChops.add(page, _noise(page.size, d.noise_amplitude, d.seed),
                          scale=1.0, offset=-(d.noise_amplitude // 2))


def jpeg_bytes(image: Image.Image, quality: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality)
    return buffer.getvalue()


def image_only_pdf(image: Image.Image | bytes) -> bytes:
    """A one-page A4 landscape PDF holding only `image`, with no text layer.

    A PIL image is stored losslessly; JPEG bytes are stored as they are, so the
    quality the caller chose is the quality in the file.
    """
    pdf = FPDF(orientation="L", unit="mm", format="A4")
    pdf.set_creation_date(PDF_CREATED)
    pdf.set_margins(0, 0, 0)
    pdf.set_auto_page_break(False)
    pdf.add_page()
    source = io.BytesIO(image) if isinstance(image, bytes) else image
    pdf.image(source, x=0, y=0, w=_PAGE_MM[0], h=_PAGE_MM[1])
    return bytes(pdf.output())
