"""Write a generated dataset to disk with a two-sided layout (EVALUATION section 4).

    <out>/documents/doc-0001.pdf      runtime input: the only thing a system under test may read
    <out>/ground_truth/doc-0001.json  scorer-only
    <out>/manifest.json               seed, versions, per-file hashes and the dataset hash

The output is byte-reproducible for a given seed, count and fpdf2 version. An existing non-empty
output directory is never overwritten.
"""

import hashlib
import json
from importlib.metadata import version
from pathlib import Path
from typing import Any

from ledgerlens.synthetic.generator import generate
from ledgerlens.synthetic.render import render_pdf

GENERATOR_VERSION = "0.1.0"
DOCUMENTS_DIR = "documents"
GROUND_TRUTH_DIR = "ground_truth"


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(value: Any) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def write_dataset(out_dir: Path, *, seed: int, count: int) -> dict[str, Any]:
    """Generate, render and write a dataset. Returns the manifest."""
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty directory: {out_dir}")

    files: dict[str, bytes] = {}
    entries = []
    for item in generate(seed, count):
        document = f"{DOCUMENTS_DIR}/{item.doc_id}.pdf"
        truth = f"{GROUND_TRUTH_DIR}/{item.doc_id}.json"
        files[document] = render_pdf(item.invoice, item.template)
        files[truth] = _json_bytes(
            {
                "invoice": item.invoice.model_dump(mode="json", exclude_none=True),
                "expected": item.expected.to_json(),
            }
        )
        entries.append(
            {
                "id": item.doc_id,
                "template": item.template,
                "document": document,
                "document_sha256": _sha256(files[document]),
                "ground_truth": truth,
                "ground_truth_sha256": _sha256(files[truth]),
            }
        )

    # Hash over (path, content hash) pairs, so any change to any file changes the dataset hash.
    listing = "".join(f"{path}\t{_sha256(data)}\n" for path, data in sorted(files.items()))
    manifest = {
        "generator": "ledgerlens.synthetic",
        "generator_version": GENERATOR_VERSION,
        "fpdf2_version": version("fpdf2"),
        "seed": seed,
        "count": count,
        "dataset_sha256": _sha256(listing.encode()),
        "documents": entries,
    }

    for path, data in files.items():
        target = out_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (out_dir / "manifest.json").write_bytes(_json_bytes(manifest))
    return manifest
