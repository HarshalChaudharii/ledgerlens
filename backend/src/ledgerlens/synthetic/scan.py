"""Turn a rendered digital invoice into an image-only "scanned" PDF (M2 step 8).

    digital PDF --pypdfium2--> grayscale page image --Pillow--> JPEG --fpdf2--> image-only PDF

The result has no text layer: a system under test must read the pixels. Two qualities:

- ``clean_scan``: rasterised and JPEG-encoded at high quality, nothing else;
- ``degraded_scan``: also rotated by a small angle (the page is enlarged, never clipped), blurred,
  lowered in contrast, given additive pixel noise and JPEG-encoded at a lower quality.

Reproducibility does not rely on any global random state. Every random choice, including each
noise pixel, comes from a ``random.Random`` seeded from the dataset seed and the document id, and
Pillow's operations used here (rotate, GaussianBlur, Contrast, point, ImageChops, the JPEG
encoder) are deterministic for a given Pillow build. ``Image.effect_noise`` is deliberately not
used: it takes no seed. The bytes are reproducible for the pinned pypdfium2/PDFium, Pillow
(libjpeg) and fpdf2 versions recorded in the dataset manifest; another version may change them.
"""

import io
import random
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any, Literal

import pypdfium2 as pdfium
from fpdf import FPDF
from PIL import Image, ImageChops, ImageEnhance, ImageFilter

Quality = Literal["digital", "clean_scan", "degraded_scan"]
QUALITIES: tuple[Quality, ...] = ("digital", "clean_scan", "degraded_scan")

_FIXED_DATE = datetime(2026, 1, 1, tzinfo=UTC)
_MM_PER_INCH = 25.4

DPI = 200
CLEAN_JPEG_QUALITY = 90

# Moderate degradation, fixed before any extractor was run on a scan. Each degraded document
# draws its own parameters uniformly from these ranges (rotation also takes a random sign).
ROTATION_DEGREES = (0.4, 1.5)
BLUR_RADIUS = (0.5, 0.9)
CONTRAST = (0.7, 0.9)
NOISE_AMPLITUDE = (20, 40)  # per-pixel noise in [-amplitude, +amplitude] grey levels
DEGRADED_JPEG_QUALITY = (45, 65)


@dataclass(frozen=True)
class ScanParams:
    """Every parameter of one scan, recorded in the dataset manifest."""

    quality: Literal["clean_scan", "degraded_scan"]
    dpi: int
    jpeg_quality: int
    rotation_degrees: float = 0.0
    blur_radius: float = 0.0
    contrast: float = 1.0
    noise_amplitude: int = 0
    noise_seed: int = 0

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def draw_params(quality: Literal["clean_scan", "degraded_scan"], rng: random.Random) -> ScanParams:
    """Parameters for one scan. A clean scan draws nothing from ``rng``."""
    if quality == "clean_scan":
        return ScanParams(quality, DPI, CLEAN_JPEG_QUALITY)
    sign = rng.choice((-1, 1))
    return ScanParams(
        quality=quality,
        dpi=DPI,
        jpeg_quality=rng.randint(*DEGRADED_JPEG_QUALITY),
        rotation_degrees=round(sign * rng.uniform(*ROTATION_DEGREES), 2),
        blur_radius=round(rng.uniform(*BLUR_RADIUS), 2),
        contrast=round(rng.uniform(*CONTRAST), 2),
        noise_amplitude=rng.randint(*NOISE_AMPLITUDE),
        noise_seed=rng.getrandbits(64),
    )


def rasterise(pdf_bytes: bytes, dpi: int) -> Image.Image:
    """The first (only) page as an 8-bit grayscale image."""
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        if len(document) != 1:
            raise ValueError(f"expected a one-page PDF, got {len(document)} pages")
        page = document[0]
        try:
            bitmap = page.render(scale=dpi / 72, grayscale=True)
            image: Image.Image = bitmap.to_pil().convert("L")
            bitmap.close()
            return image
        finally:
            page.close()
    finally:
        document.close()


def _noise(size: tuple[int, int], amplitude: int, rng: random.Random) -> Image.Image:
    """A seeded noise image with values 0..amplitude."""
    raw = Image.frombytes("L", size, rng.randbytes(size[0] * size[1]))
    return raw.point([value * amplitude // 255 for value in range(256)])


def degrade(image: Image.Image, params: ScanParams) -> Image.Image:
    """Apply the scan's degradation (nothing for a clean scan)."""
    if params.rotation_degrees:
        # expand=True enlarges the canvas to hold the whole rotated page: nothing is clipped.
        image = image.rotate(
            params.rotation_degrees,
            resample=Image.Resampling.BICUBIC,
            expand=True,
            fillcolor=255,
        )
    if params.blur_radius:
        image = image.filter(ImageFilter.GaussianBlur(params.blur_radius))
    if params.contrast != 1.0:
        image = ImageEnhance.Contrast(image).enhance(params.contrast)
    if params.noise_amplitude:
        rng = random.Random(params.noise_seed)  # noqa: S311 - synthetic data, not security
        lighter = _noise(image.size, params.noise_amplitude, rng)
        darker = _noise(image.size, params.noise_amplitude, rng)
        image = ImageChops.subtract(ImageChops.add(image, lighter), darker)
    return image


def jpeg_bytes(image: Image.Image, quality: int, dpi: int) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=quality, optimize=False, progressive=False, dpi=(dpi, dpi))
    return buffer.getvalue()


def image_pdf(jpeg: bytes, size_px: tuple[int, int], dpi: int, *, compress: bool = True) -> bytes:
    """A one-page PDF holding only the JPEG (embedded verbatim), page size = image size."""
    width_mm, height_mm = (px / dpi * _MM_PER_INCH for px in size_px)
    pdf = FPDF(unit="mm", format=(width_mm, height_mm))
    pdf.set_creation_date(_FIXED_DATE)
    pdf.set_compression(compress)
    pdf.set_margins(0, 0, 0)
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()
    pdf.image(io.BytesIO(jpeg), x=0, y=0, w=width_mm, h=height_mm)
    return bytes(pdf.output())


def scan_image(digital_pdf: bytes, params: ScanParams) -> Image.Image:
    """The degraded page image, before JPEG encoding."""
    return degrade(rasterise(digital_pdf, params.dpi), params)


def scan_pdf(digital_pdf: bytes, params: ScanParams) -> bytes:
    """Rasterise, degrade, encode and wrap: an image-only PDF of the same page."""
    image = scan_image(digital_pdf, params)
    return image_pdf(jpeg_bytes(image, params.jpeg_quality, params.dpi), image.size, params.dpi)
