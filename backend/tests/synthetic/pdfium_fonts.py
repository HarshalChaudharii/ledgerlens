"""Test helpers: which font PDFium actually draws with, and rendering without system fonts.

PDFium's system-font provider is process-wide, so ``NO_SYSTEM_FONTS_PRELUDE`` is meant for a
child process, which it configures before anything is rendered.
"""

import ctypes
import hashlib
from dataclasses import dataclass

import pypdfium2 as pdfium
import pypdfium2.raw as pdfium_c


@dataclass(frozen=True)
class UsedFont:
    base_name: str  # the name the PDF asks for, e.g. "Helvetica-Bold"
    family: str  # the family PDFium actually draws with, e.g. "Arial"
    embedded: bool
    data_sha256: str  # of the font data PDFium draws with (the substitute, if not embedded)


def used_fonts(document: bytes) -> dict[str, UsedFont]:
    """Every font on the first page, keyed by base name."""
    pdf = pdfium.PdfDocument(document)
    try:
        page = pdf[0]
        fonts: dict[str, UsedFont] = {}
        for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_TEXT]):
            font = pdfium_c.FPDFTextObj_GetFont(obj.raw)
            fonts.setdefault(_text(pdfium_c.FPDFFont_GetBaseFontName, font), _used(font))
        page.close()
        return fonts
    finally:
        pdf.close()


def _text(getter: object, font: object) -> str:
    size = getter(font, None, 0)  # type: ignore[operator]
    buffer = ctypes.create_string_buffer(size)
    getter(font, buffer, size)  # type: ignore[operator]
    return buffer.value.decode()


def _used(font: object) -> UsedFont:
    length = ctypes.c_size_t(0)
    pdfium_c.FPDFFont_GetFontData(font, None, 0, ctypes.byref(length))
    data = (ctypes.c_ubyte * length.value)()
    pdfium_c.FPDFFont_GetFontData(font, data, length.value, ctypes.byref(length))
    return UsedFont(
        base_name=_text(pdfium_c.FPDFFont_GetBaseFontName, font),
        family=_text(pdfium_c.FPDFFont_GetFamilyName, font),
        embedded=bool(pdfium_c.FPDFFont_GetIsEmbedded(font)),
        data_sha256=hashlib.sha256(bytes(data)[: length.value]).hexdigest(),
    )


# Run first in a child process: PDFium then sees no system fonts and must use what the PDF
# embeds, or its own built-in fallback.
NO_SYSTEM_FONTS_PRELUDE = """
import ctypes
import pypdfium2.raw as _c
_info = _c.FPDF_SYSFONTINFO()
_info.version = 1
_types = dict(_c.FPDF_SYSFONTINFO._fields_)
_keep = [_info]
for _name, _fn in {
    "Release": lambda this: None,
    "EnumFonts": lambda this, mapper: None,
    "MapFont": lambda this, weight, italic, charset, pitch, face, exact: None,
    "GetFont": lambda this, face: None,
    "GetFontData": lambda this, font, table, buf, size: 0,
    "GetFaceName": lambda this, font, buf, size: 0,
    "GetFontCharset": lambda this, font: 0,
    "DeleteFont": lambda this, font: None,
}.items():
    _wrapped = _types[_name](_fn)
    _keep.append(_wrapped)
    setattr(_info, _name, _wrapped)
_c.FPDF_SetSystemFontInfo(ctypes.byref(_info))
"""
