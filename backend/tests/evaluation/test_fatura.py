"""FATURA v2 download and archive safety (M2 step 9), with small synthetic fixtures only.

No test downloads the real dataset: downloads go through an injected opener.
"""

import hashlib
import io
import stat
import zipfile
from pathlib import Path
from typing import BinaryIO

import pytest

from ledgerlens.evaluation import fatura
from ledgerlens.evaluation.fatura import (
    FaturaError,
    ensure_archive,
    read_member,
    safe_names,
)

PAYLOAD = b"not really a zip, just bytes to verify" * 100
MD5 = hashlib.md5(PAYLOAD, usedforsecurity=False).hexdigest()
SHA256 = hashlib.sha256(PAYLOAD).hexdigest()


def _opener(data: bytes, calls: list[str]) -> fatura.Opener:
    def opener(url: str) -> BinaryIO:
        calls.append(url)
        return io.BytesIO(data)

    return opener


def _never(url: str) -> BinaryIO:
    raise AssertionError(f"unexpected download of {url}")


def test_downloads_verifies_and_then_reuses(tmp_path: Path) -> None:
    calls: list[str] = []
    archive, found, downloaded = ensure_archive(
        tmp_path, size=len(PAYLOAD), md5=MD5, sha256=SHA256, opener=_opener(PAYLOAD, calls)
    )
    assert downloaded and calls == [fatura.ARCHIVE_URL]
    assert archive.read_bytes() == PAYLOAD
    assert found.sha256 == hashlib.sha256(PAYLOAD).hexdigest()
    assert not (tmp_path / "FATURA2.zip.part").exists()

    again, found_again, downloaded_again = ensure_archive(
        tmp_path, size=len(PAYLOAD), md5=MD5, sha256=SHA256, opener=_never
    )
    assert (again, found_again, downloaded_again) == (archive, found, False)


@pytest.mark.parametrize(
    "served",
    [PAYLOAD[:-1], PAYLOAD + b"x", PAYLOAD[:-1] + b"?"],
    ids=["short", "long", "corrupt"],
)
def test_a_download_that_does_not_verify_leaves_nothing(tmp_path: Path, served: bytes) -> None:
    with pytest.raises(FaturaError, match="does not verify"):
        ensure_archive(
            tmp_path, size=len(PAYLOAD), md5=MD5, sha256=SHA256, opener=_opener(served, [])
        )
    assert list(tmp_path.iterdir()) == []


def test_an_existing_archive_that_does_not_verify_is_refused_not_overwritten(
    tmp_path: Path,
) -> None:
    existing = tmp_path / "FATURA2.zip"
    existing.write_bytes(b"something else")
    with pytest.raises(FaturaError, match="does not verify"):
        ensure_archive(tmp_path, size=len(PAYLOAD), md5=MD5, sha256=SHA256, opener=_never)
    assert existing.read_bytes() == b"something else"


def test_an_archive_with_the_right_md5_but_another_sha256_is_refused(tmp_path: Path) -> None:
    existing = tmp_path / "FATURA2.zip"
    existing.write_bytes(PAYLOAD)
    with pytest.raises(FaturaError, match="does not verify"):
        ensure_archive(tmp_path, size=len(PAYLOAD), md5=MD5, sha256="0" * 64, opener=_never)
    assert existing.read_bytes() == PAYLOAD


def test_downloads_only_from_zenodo() -> None:
    with pytest.raises(FaturaError, match=r"only https://zenodo\.org/"):
        fatura._urlopen("http://zenodo.org/records/1/files/x")
    with pytest.raises(FaturaError, match=r"only https://zenodo\.org/"):
        fatura._urlopen("file:///etc/passwd")


def _zip(tmp_path: Path, members: dict[str, bytes], *, symlink: str | None = None) -> Path:
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in members.items():
            zf.writestr(name, data)
        if symlink:
            info = zipfile.ZipInfo(symlink)
            info.external_attr = (stat.S_IFLNK | 0o777) << 16
            zf.writestr(info, "target")
    return path


def test_safe_names_accepts_an_ordinary_archive(tmp_path: Path) -> None:
    path = _zip(tmp_path, {"invoices_dataset_final/Annotations/a.json": b"{}"})
    with zipfile.ZipFile(path) as zf:
        assert safe_names(zf) == ["invoices_dataset_final/Annotations/a.json"]
        assert read_member(zf, "invoices_dataset_final/Annotations/a.json") == b"{}"


@pytest.mark.parametrize(
    "name", ["../evil.json", "a/../../evil.json", "/etc/evil", "C:/evil", "a\\b.json"]
)
def test_safe_names_refuses_unsafe_paths(tmp_path: Path, name: str) -> None:
    path = tmp_path / "a.zip"
    with zipfile.ZipFile(path, "w") as zf:
        info = zipfile.ZipInfo("placeholder")
        info.filename = name  # bypass zipfile's own normalisation, as a hostile archive would
        zf.writestr(info, b"x")
    with zipfile.ZipFile(path) as zf, pytest.raises(FaturaError, match="unsafe member name"):
        safe_names(zf)


def test_safe_names_refuses_symlinks(tmp_path: Path) -> None:
    path = _zip(tmp_path, {"a.json": b"{}"}, symlink="link")
    with zipfile.ZipFile(path) as zf, pytest.raises(FaturaError, match="symlink"):
        safe_names(zf)


def test_safe_names_refuses_a_zip_bomb_ratio(tmp_path: Path) -> None:
    path = _zip(tmp_path, {"bomb.json": b"0" * 1_000_000})
    with zipfile.ZipFile(path) as zf, pytest.raises(FaturaError, match="compression ratio"):
        safe_names(zf)
