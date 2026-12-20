"""Write the API's OpenAPI schema, the contract the frontend's types are generated from.

    uv run python -m ledgerlens.api.export_openapi <output.json>    (``pnpm run api:types``)

No server, database or network is needed: the schema comes from ``app.openapi()`` of an app
built with fixed test settings (nothing environment-specific can leak in), written with sorted
keys and a final newline, so the same code always produces the same bytes.
"""

import json
import sys
from pathlib import Path
from typing import Any

from ledgerlens.core.config import Settings


def schema() -> dict[str, Any]:
    from ledgerlens.main import create_app  # imported here: building the app reads settings

    settings = Settings(_env_file=None, environment="development", log_json=False)
    return create_app(settings).openapi()


def render() -> str:
    return json.dumps(schema(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m ledgerlens.api.export_openapi <output.json>", file=sys.stderr)
        return 2
    path = Path(args[0])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(render().encode("utf-8"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
