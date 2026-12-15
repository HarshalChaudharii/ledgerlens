"""FATURA v2: reproducible download and safe, read-only access to the archive (M2 step 9).

    uv run python -m ledgerlens.evaluation.fatura download

FATURA (Limam, Dhiaf and Kessentini, 2023; Zenodo record 10371464, DOI 10.5281/zenodo.10371464,
CC BY 4.0) is an independent synthetic invoice dataset: 50 templates x 200 invoices, each
rendered on a white and on a coloured background. It is the external extraction check of
EVALUATION §3. The archive is downloaded by this script into a git-ignored folder and never
committed.

- **Checksum:** the archive must match the size and MD5 that Zenodo publishes for the record,
  and the SHA-256 recorded from the first verified download (``ARCHIVE_SHA256``).
- **Reuse:** an existing archive is reused only if it verifies. One that does not is refused, not
  overwritten: deleting it is left to the user.
- **Atomic download:** bytes go to a ``.part`` file, which is renamed only after verification.
- **Safe archive handling:** the archive is untrusted. It is read in place with ``zipfile``,
  never extracted wholesale. Every member name is checked (no absolute path, drive, ``..`` or
  symlink), and the declared sizes are bounded, before any member is read.
"""

import hashlib
import stat
import sys
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import BinaryIO

RECORD_ID = 10371464
DOI = "10.5281/zenodo.10371464"
LICENCE = "CC BY 4.0"
ARCHIVE_NAME = "FATURA2.zip"
ARCHIVE_URL = f"https://zenodo.org/records/{RECORD_ID}/files/{ARCHIVE_NAME}?download=1"
ARCHIVE_SIZE = 690_717_658
ARCHIVE_MD5 = "4c9404462f22c5241eb1a290a02eb2a2"  # published by Zenodo for the record
# computed from the verified download (2026-12-15); pins the archive's identity beyond MD5
ARCHIVE_SHA256 = "984e3812b8b7c632e668a2dd92afab5ae44631face24efe53e543910e5fca474"
ATTRIBUTION = (
    "FATURA Dataset by Mahmoud Limam, Marwa Dhiaf and Yousri Kessentini (Digital Research "
    f"Center of Sfax), Zenodo, doi:{DOI}, licensed CC BY 4.0; paper: arXiv:2311.11856."
)

REPO = Path(__file__).resolve().parents[4]
DEFAULT_DIR = REPO / "evaluations" / "datasets" / "external" / "fatura-v2"  # git-ignored

# Bounds for an untrusted archive: well above FATURA's real totals, far below a zip bomb.
MAX_MEMBERS = 100_000
MAX_TOTAL_UNCOMPRESSED = 8 * 1024**3
MAX_MEMBER_UNCOMPRESSED = 64 * 1024**2
MAX_RATIO = 200
_CHUNK = 1 << 20

Opener = Callable[[str], BinaryIO]


class FaturaError(Exception):
    """The archive is missing, does not verify, or is unsafe to read."""


@dataclass(frozen=True)
class Digests:
    size: int
    md5: str
    sha256: str


def digests(path: Path) -> Digests:
    md5, sha256, size = hashlib.md5(usedforsecurity=False), hashlib.sha256(), 0
    with path.open("rb") as f:
        while chunk := f.read(_CHUNK):
            md5.update(chunk)
            sha256.update(chunk)
            size += len(chunk)
    return Digests(size, md5.hexdigest(), sha256.hexdigest())


def _check(found: Digests, size: int, md5: str, sha256: str, where: Path) -> None:
    if (found.size, found.md5, found.sha256) != (size, md5, sha256):
        raise FaturaError(
            f"{where.name} does not verify: size {found.size}, md5 {found.md5}, "
            f"sha256 {found.sha256}; expected size {size}, md5 {md5}, sha256 {sha256}"
        )


def _urlopen(url: str) -> BinaryIO:
    if not url.startswith("https://zenodo.org/"):
        raise FaturaError(f"refusing to download from {url!r}: only https://zenodo.org/")
    # the scheme and host are checked above
    request = urllib.request.Request(url, headers={"User-Agent": "ledgerlens-dataset-fetch"})  # noqa: S310
    return urllib.request.urlopen(request, timeout=60)  # type: ignore[no-any-return]  # noqa: S310


def ensure_archive(
    directory: Path = DEFAULT_DIR,
    *,
    url: str = ARCHIVE_URL,
    size: int = ARCHIVE_SIZE,
    md5: str = ARCHIVE_MD5,
    sha256: str = ARCHIVE_SHA256,
    opener: Opener = _urlopen,
) -> tuple[Path, Digests, bool]:
    """(archive path, its digests, whether it was downloaded now). Reuses a verified archive."""
    archive = directory / ARCHIVE_NAME
    if archive.exists():
        found = digests(archive)
        _check(found, size, md5, sha256, archive)  # refuse, never overwrite, an archive that fails
        return archive, found, False
    directory.mkdir(parents=True, exist_ok=True)
    part = archive.with_name(archive.name + ".part")
    with opener(url) as response, part.open("wb") as out:
        written = 0
        while chunk := response.read(_CHUNK):
            written += len(chunk)
            if written > size:
                break  # longer than published: stop early, the check below fails
            out.write(chunk)
    found = digests(part)
    try:
        _check(found, size, md5, sha256, part)
    except FaturaError:
        part.unlink()
        raise
    part.replace(archive)
    return archive, found, True


def safe_names(archive: zipfile.ZipFile) -> list[str]:
    """Every member's name, after checking that the archive is safe to read member by member."""
    infos = archive.infolist()
    if len(infos) > MAX_MEMBERS:
        raise FaturaError(f"too many members: {len(infos)}")
    total = 0
    for info in infos:
        name = info.filename
        path = PurePosixPath(name)
        if (
            not name
            # the raw name too: on Windows, zipfile turns "\\" into "/" when reading
            or "\\" in info.orig_filename
            or "\\" in name
            or path.is_absolute()
            or ".." in path.parts
            or (path.parts and path.parts[0].endswith(":"))
        ):
            raise FaturaError(f"unsafe member name: {name!r}")
        if stat.S_ISLNK(info.external_attr >> 16):
            raise FaturaError(f"symlink member: {name!r}")
        if info.file_size > MAX_MEMBER_UNCOMPRESSED:
            raise FaturaError(f"member too large: {name!r}")
        if info.compress_size and info.file_size / info.compress_size > MAX_RATIO:
            raise FaturaError(f"suspicious compression ratio: {name!r}")
        total += info.file_size
    if total > MAX_TOTAL_UNCOMPRESSED:
        raise FaturaError(f"archive expands to {total} bytes")
    return [info.filename for info in infos]


def read_member(archive: zipfile.ZipFile, name: str) -> bytes:
    """One member's bytes, read with its declared size as the limit."""
    info = archive.getinfo(name)
    with archive.open(info) as f:
        data = f.read(info.file_size + 1)
    if len(data) != info.file_size:
        raise FaturaError(f"{name!r} is not its declared size")
    return data


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] != ["download"]:
        print("usage: python -m ledgerlens.evaluation.fatura download", file=sys.stderr)
        return 2
    archive, found, downloaded = ensure_archive()
    print(f"{'downloaded' if downloaded else 'reused'} {archive}")
    print(f"size {found.size}  md5 {found.md5}  sha256 {found.sha256}")
    with zipfile.ZipFile(archive) as zf:
        print(f"{len(safe_names(zf))} members, all names and sizes checked")
    return 0


if __name__ == "__main__":
    sys.exit(main())
