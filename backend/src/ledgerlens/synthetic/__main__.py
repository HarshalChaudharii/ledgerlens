"""Generate a synthetic invoice dataset.

uv run python -m ledgerlens.synthetic --seed 20260313 --count 8 --out <directory>
"""

import argparse
from pathlib import Path

from ledgerlens.synthetic.dataset import write_dataset


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.synthetic", description=__doc__)
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)

    manifest = write_dataset(args.out, seed=args.seed, count=args.count)
    print(f"wrote {manifest['count']} documents to {args.out}")
    print(f"dataset_sha256 {manifest['dataset_sha256']}")


if __name__ == "__main__":
    main()
