"""Leakage checks (EVALUATION section 4).

1. **Scorer-only paths untouched.** A Python audit hook records every file opened through Python
   (not natively by C extensions) while predictions are made; any path under ``ground_truth/``
   is a violation. This catches a provider (or harness bug) reading answers by path, which the
   bytes-only interface alone cannot rule out.
2. **Label-perturbation invariance.** Ground truth is perturbed in a copy of the dataset and the
   prediction phase runs again. Model-visible requests (by hash) and predictions must be
   identical. Run only with deterministic providers (rules, replay mock), never a live model,
   so model randomness cannot be mistaken for leakage.
"""

import json
import os
import shutil
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

_recorders: list[list[str]] = []
_hook_installed = False


def _audit(event: str, args: tuple[Any, ...]) -> None:
    if event == "open" and _recorders and isinstance(args[0], str | bytes | os.PathLike):
        path = os.fsdecode(args[0])
        for recorder in _recorders:
            recorder.append(path)


@contextmanager
def record_opened_files() -> Iterator[list[str]]:
    """Yield a list that collects every path opened in this process inside the block."""
    global _hook_installed
    if not _hook_installed:
        sys.addaudithook(_audit)  # audit hooks cannot be removed; it is inert when idle
        _hook_installed = True
    recorder: list[str] = []
    _recorders.append(recorder)
    try:
        yield recorder
    finally:
        _recorders.remove(recorder)


def opened_under(opened: list[str], directory: Path) -> list[str]:
    root = directory.resolve()
    return sorted({p for p in opened if Path(p).resolve().is_relative_to(root)})


def _perturb(value: Any) -> Any:
    """Change every leaf: strings reversed and marked, numbers shifted, lists reversed."""
    if isinstance(value, dict):
        return {key: _perturb(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_perturb(item) for item in reversed(value)]
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return value + 1
    if isinstance(value, str):
        return "~" + value[::-1]
    return value


def perturbed_copy(dataset_root: Path, destination: Path, ground_truth_dir: str) -> Path:
    """Copy a dataset and replace every ground-truth file with a perturbed version."""
    target = destination / dataset_root.name
    shutil.copytree(dataset_root, target)
    for path in sorted((target / ground_truth_dir).glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        path.write_text(json.dumps(_perturb(data), sort_keys=True), encoding="utf-8")
    return target
