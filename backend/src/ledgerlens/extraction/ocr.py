"""OCR for image-only PDFs: Tesseract through its command-line program (M2 step 8).

    PDF bytes --pypdfium2--> grayscale PNG per page --tesseract (TSV)--> words --> text lines

Tesseract is an external program, not a Python dependency. It is located, in order, from the
``LEDGERLENS_TESSERACT_CMD`` environment variable, the ``PATH``, or the default Windows install
location; ``docs/OCR-SETUP.md`` covers installation and verification. It is run with an argument
list (never a shell), an explicit language, a timeout and ``OMP_THREAD_LIMIT=1`` (single-threaded,
so repeated runs give the same output). A non-zero exit, a timeout or unparseable output raises
``OcrError``; nothing is retried. Page images go to a private temporary directory that is removed
on every path, including failures.

Tesseract groups words into blocks and lines by its own layout analysis, which separates the
columns of a table. The text is therefore rebuilt here from word boxes: words are grouped into
rows by their vertical position after removing the page's skew (estimated from Tesseract's own
lines), and a wide horizontal gap inside a row becomes a tab, so that two side-by-side columns
stay distinguishable to the rules.
"""

import csv
import hashlib
import io
import itertools
import os
import re
import shutil
import statistics
import subprocess
import tempfile
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium

ENV_VAR = "LEDGERLENS_TESSERACT_CMD"
WINDOWS_DEFAULT = Path("C:/Program Files/Tesseract-OCR/tesseract.exe")
REQUIRED_MAJOR = 5

Runner = Callable[..., "subprocess.CompletedProcess[bytes]"]


class OcrError(Exception):
    """Tesseract is missing, failed, timed out or returned output that cannot be parsed."""


def find_executable(environ: Mapping[str, str] | None = None) -> str:
    """The Tesseract program to run. Raises OcrError when none is found."""
    environ = os.environ if environ is None else environ
    if configured := environ.get(ENV_VAR):
        if not Path(configured).is_file():
            raise OcrError(f"{ENV_VAR} does not name a file")
        return configured
    if found := shutil.which("tesseract"):
        return found
    if WINDOWS_DEFAULT.is_file():
        return str(WINDOWS_DEFAULT)
    raise OcrError(f"Tesseract was not found: install it (docs/OCR-SETUP.md) or set {ENV_VAR}")


@dataclass(frozen=True)
class Word:
    text: str
    left: int
    top: int
    width: int
    height: int
    confidence: float
    line_key: tuple[int, int, int, int]  # Tesseract's (page, block, paragraph, line)

    @property
    def centre(self) -> tuple[float, float]:
        return self.left + self.width / 2, self.top + self.height / 2


@dataclass(frozen=True)
class TesseractInfo:
    """What makes OCR output reproducible: recorded in every run manifest."""

    version: str  # the first line of ``tesseract --version``
    language: str
    traineddata_sha256: str


_VERSION_RE = re.compile(r"^tesseract v?(\d+)\.(\d+)\.(\d+)\S*", re.ASCII)
_LANGS_RE = re.compile(r'List of available languages in "(?P<dir>[^"]+)"')


@dataclass(frozen=True)
class Tesseract:
    executable: str
    language: str = "eng"
    psm: int = 3
    oem: int = 1  # the LSTM engine
    dpi: int = 300  # rasterisation resolution for OCR
    timeout_s: float = 120.0
    runner: Runner = subprocess.run  # injectable so that tests need no Tesseract

    def settings(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "psm": self.psm,
            "oem": self.oem,
            "dpi": self.dpi,
            "timeout_s": self.timeout_s,
            "omp_thread_limit": 1,
        }

    def _run(self, args: Sequence[str]) -> bytes:
        env = {**os.environ, "OMP_THREAD_LIMIT": "1"}
        try:
            result = self.runner(
                [self.executable, *args],
                capture_output=True,
                timeout=self.timeout_s,
                check=False,
                shell=False,
                env=env,
            )
        except FileNotFoundError as error:
            raise OcrError("the Tesseract program could not be started") from error
        except subprocess.TimeoutExpired as error:
            raise OcrError(f"Tesseract timed out after {self.timeout_s} s") from error
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", "replace").strip()[:300]
            raise OcrError(f"Tesseract exited with code {result.returncode}: {detail}")
        return bytes(result.stdout)

    def info(self) -> TesseractInfo:
        """Check the program and language data. Raises OcrError if either is unusable."""
        first = self._run(["--version"]).decode("utf-8", "replace").strip().splitlines()
        version = first[0].strip() if first else ""
        if not (m := _VERSION_RE.match(version)) or int(m[1]) != REQUIRED_MAJOR:
            raise OcrError(f"expected Tesseract {REQUIRED_MAJOR}.x, got {version!r}")
        listing = self._run(["--list-langs"]).decode("utf-8", "replace")
        langs = {line.strip() for line in listing.splitlines()[1:]}
        if self.language not in langs:
            raise OcrError(f"Tesseract has no {self.language!r} language data")
        if not (d := _LANGS_RE.search(listing)):
            raise OcrError("cannot locate Tesseract's language data directory")
        traineddata = Path(d["dir"]) / f"{self.language}.traineddata"
        if not traineddata.is_file():
            raise OcrError(f"missing {traineddata.name}")
        digest = hashlib.sha256(traineddata.read_bytes()).hexdigest()
        return TesseractInfo(version, self.language, digest)

    def words(self, png: bytes, page: int = 1) -> list[Word]:
        """OCR one page image. Returns the recognised words with their boxes."""
        with tempfile.TemporaryDirectory(prefix="ledgerlens-ocr-") as directory:
            image = Path(directory) / "page.png"
            image.write_bytes(png)
            output = self._run(
                [
                    str(image),
                    "stdout",
                    "-l",
                    self.language,
                    "--oem",
                    str(self.oem),
                    "--psm",
                    str(self.psm),
                    "--dpi",
                    str(self.dpi),
                    "tsv",
                ]
            )
        return parse_tsv(output.decode("utf-8", "replace"), page)


def parse_tsv(tsv: str, page: int = 1) -> list[Word]:
    """Word rows (level 5, non-empty text) of Tesseract's TSV output."""
    reader = csv.DictReader(io.StringIO(tsv), delimiter="\t", quoting=csv.QUOTE_NONE)
    expected = {"level", "block_num", "par_num", "line_num", "left", "top", "width", "height"}
    if reader.fieldnames is None or not expected | {"conf", "text"} <= set(reader.fieldnames):
        raise OcrError("unexpected Tesseract TSV header")
    words = []
    try:
        for row in reader:
            text = (row.get("text") or "").strip()
            if row["level"] != "5" or not text:
                continue
            words.append(
                Word(
                    text=text,
                    left=int(row["left"]),
                    top=int(row["top"]),
                    width=int(row["width"]),
                    height=int(row["height"]),
                    confidence=float(row["conf"]),
                    line_key=(
                        page,
                        int(row["block_num"]),
                        int(row["par_num"]),
                        int(row["line_num"]),
                    ),
                )
            )
    except (KeyError, ValueError) as error:
        raise OcrError("malformed Tesseract TSV row") from error
    return words


# --- rebuilding text lines from word boxes ---------------------------------------------------

ROW_TOLERANCE = 0.6  # a word joins a row if its centre is within this many median heights
COLUMN_GAP = 3.0  # a gap wider than this many median heights separates two columns


def page_skew(words: Sequence[Word]) -> float:
    """The median slope (dy/dx) of Tesseract's own multi-word lines; 0 when there are none."""
    by_line: dict[tuple[int, int, int, int], list[Word]] = {}
    for word in words:
        by_line.setdefault(word.line_key, []).append(word)
    slopes = []
    for line in by_line.values():
        if len(line) < 2:
            continue
        line = sorted(line, key=lambda w: w.left)
        (x0, y0), (x1, y1) = line[0].centre, line[-1].centre
        if x1 - x0 > 0:
            slopes.append((y1 - y0) / (x1 - x0))
    return statistics.median(slopes) if slopes else 0.0


def rebuild_lines(words: Sequence[Word]) -> list[str]:
    """Rows of words in reading order; a wide gap inside a row is written as a tab."""
    if not words:
        return []
    skew = page_skew(words)
    height = statistics.median(w.height for w in words)

    def level(word: Word) -> float:
        x, y = word.centre
        return y - skew * x  # the vertical position with the page's skew removed

    rows: list[list[Word]] = []
    levels: list[float] = []
    for word in sorted(words, key=level):
        if rows and abs(level(word) - levels[-1]) <= ROW_TOLERANCE * height:
            rows[-1].append(word)
            levels[-1] = statistics.fmean(level(w) for w in rows[-1])
        else:
            rows.append([word])
            levels.append(level(word))

    lines = []
    for row in rows:
        row.sort(key=lambda w: w.left)
        parts = [row[0].text]
        for previous, word in itertools.pairwise(row):
            gap = word.left - (previous.left + previous.width)
            parts.append(("\t" if gap > COLUMN_GAP * height else " ") + word.text)
        lines.append("".join(parts))
    return lines


def page_images(pdf_bytes: bytes, dpi: int) -> list[bytes]:
    """Every page rasterised in 8-bit grayscale, as PNG bytes."""
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        images = []
        for page in document:
            bitmap = page.render(scale=dpi / 72, grayscale=True)
            buffer = io.BytesIO()
            bitmap.to_pil().convert("L").save(buffer, "PNG", dpi=(dpi, dpi))
            bitmap.close()
            page.close()
            images.append(buffer.getvalue())
        return images
    finally:
        document.close()


def ocr_pdf(pdf_bytes: bytes, tesseract: Tesseract) -> str:
    """The OCR text of every page: rebuilt lines, pages separated by a blank line."""
    pages = []
    for number, png in enumerate(page_images(pdf_bytes, tesseract.dpi), start=1):
        pages.append("\n".join(rebuild_lines(tesseract.words(png, number))))
    return "\n\n".join(pages)
