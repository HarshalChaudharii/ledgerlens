"""PDF checks and content-addressed storage on local disk (M7.1, ADR-0012).

- ``inspect_pdf`` accepts only a real PDF: the ``%PDF-`` signature, opened by pdfium, not
  encrypted, at most ``MAX_PAGES`` pages. The size limit is applied by the caller while reading.
- ``DocumentStore`` keeps each file at ``<root>/<sha256>.pdf``. A file is written once, through a
  temporary file and an atomic rename, and every read checks the hash again, so a file changed
  on disk is never served or extracted. Paths are built from the hash only, never from a name.
"""

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pypdfium2 as pdfium

from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.pdfium_lock import PDFIUM

MAX_BYTES = 10 * 1024 * 1024
MAX_PAGES = 10
MEDIA_TYPE = "application/pdf"
_SIGNATURE = b"%PDF-"


class InvalidPdf(DemoError):
    """The bytes are not an acceptable PDF."""


@dataclass(frozen=True)
class PdfInfo:
    pages: int
    page_sizes: tuple[tuple[float, float], ...]  # (width, height) in PDF points


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def inspect_pdf(data: bytes) -> PdfInfo:
    if not data.startswith(_SIGNATURE):
        raise InvalidPdf("unsupported_media", "the file is not a PDF (no %PDF- signature)")
    if len(data) > MAX_BYTES:
        raise InvalidPdf("file_too_large", f"the file is larger than {MAX_BYTES} bytes")
    with PDFIUM:
        return _inspect(data)


def _inspect(data: bytes) -> PdfInfo:
    try:
        pdf = pdfium.PdfDocument(data)
    except pdfium.PdfiumError:
        raise InvalidPdf(
            "unsupported_media", "the PDF cannot be opened (damaged or encrypted)"
        ) from None
    try:
        count = len(pdf)
        if count < 1:
            raise InvalidPdf("unsupported_media", "the PDF has no pages")
        if count > MAX_PAGES:
            raise InvalidPdf("too_many_pages", f"the PDF has {count} pages; at most {MAX_PAGES}")
        sizes = []
        for index in range(count):
            page = pdf[index]
            try:
                width, height = page.get_size()
            finally:
                page.close()
            sizes.append((round(float(width), 2), round(float(height), 2)))
        return PdfInfo(count, tuple(sizes))
    finally:
        pdf.close()


class StoredFileMismatch(RuntimeError):
    """A stored file no longer matches its hash: it was changed or damaged on disk."""


class DocumentStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    def _path(self, sha256: str) -> Path:
        if len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
            raise ValueError("not a SHA-256 hex digest")
        return self.root / f"{sha256}.pdf"

    def save(self, data: bytes) -> str:
        """Store ``data`` under its hash (once) and return the hash."""
        digest = sha256_hex(data)
        path = self._path(digest)
        if path.exists():
            self.read(digest)  # an existing file must still match
            return digest
        self.root.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=self.root, suffix=".part")
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
                file.flush()
                os.fsync(file.fileno())
            os.replace(temporary, path)
        except BaseException:
            Path(temporary).unlink(missing_ok=True)
            raise
        return digest

    def read(self, sha256: str) -> bytes:
        data = self._path(sha256).read_bytes()
        if sha256_hex(data) != sha256:
            raise StoredFileMismatch(f"stored file {sha256[:12]} does not match its hash")
        return data

    def delete(self, sha256: str) -> None:
        self._path(sha256).unlink(missing_ok=True)
