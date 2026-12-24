"""Seed a running demo API with a ready-to-show set of offline cases (`pnpm run demo:seed`).

The seed goes through the public HTTP API, exactly as the screens do: load the case, add its
sample PDF, extract it with the rules (offline), accept it, then investigate every exception with
configuration A and, where the frozen recording applies, recorded B and C. Nothing is paid for
and no live request is ever sent: the seed asks only for ``rules`` and ``recorded`` modes.
Reviews are left pending, because recording a human decision is the demo's last step.

Each run loads a fresh workspace per case, so the result never depends on older demo data (for
example a workspace loaded before migration 0008, which must be reloaded to be investigated). It
never deletes anything: remove older workspaces from the Cases screen.
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

# The journey in the README, then the cases worth opening: a price change backed by a contract
# amendment, a PO that is out of date, conflicting evidence (abstention), a duplicate that
# supersedes a quantity exception, a missing authorization, a prompt injection planted in a
# contract chunk, then two matching cases: a price over the PO and a clean invoice (clear).
DEFAULT_CASES = (
    "dev-investigation-v1/inv-001",
    "dev-investigation-v1/inv-002",
    "dev-investigation-v1/inv-003",
    "dev-investigation-v1/inv-011",
    "dev-investigation-v1/inv-012",
    "dev-investigation-v1/inv-014",
    "dev-matching-v2/doc-0001",
    "dev-matching-v2/doc-0007",
)
OFFLINE = {"A": "rules", "B": "recorded", "C": "recorded"}
FINISHED = {"succeeded", "failed", "interrupted"}

# (method, path, JSON body) -> (status, parsed JSON body or None)
Request = Callable[[str, str, Any], tuple[int, Any]]


class SeedError(RuntimeError):
    pass


@dataclass
class Seeded:
    case: str
    workspace_id: int
    invoice_id: int | None = None
    route: str | None = None
    runs: dict[str, str] = field(default_factory=dict)  # config -> status, or why not


def http(base_url: str, timeout: float = 120.0) -> Request:
    """A JSON client over ``urllib`` (no extra dependency), for http(s) URLs only."""
    if urllib.parse.urlsplit(base_url).scheme not in ("http", "https"):
        raise SeedError(f"--api must be an http(s) URL, not {base_url!r}")

    def request(method: str, path: str, body: Any = None) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(base_url.rstrip("/") + path, data=data, method=method)  # noqa: S310 (scheme checked above)
        if data is not None:
            req.add_header("Content-Type", "application/json")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as response:  # noqa: S310
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            raw = error.read()
            try:
                return error.code, json.loads(raw) if raw else None
            except ValueError:
                return error.code, None

    return request


def _expect(result: tuple[int, Any], *codes: int, what: str) -> Any:
    status, body = result
    if status not in codes:
        detail = body.get("detail") if isinstance(body, dict) else body
        raise SeedError(f"{what}: HTTP {status}: {detail}")
    return body


def _wait(request: Request, path: str, what: str, timeout: float, poll: float) -> Any:
    deadline = time.monotonic() + timeout
    while True:
        body = _expect(request("GET", path, None), 200, what=what)
        if body["status"] in FINISHED:
            return body
        if time.monotonic() > deadline:
            raise SeedError(f"{what}: still {body['status']} after {timeout:.0f} s")
        time.sleep(poll)


def seed_case(
    request: Request,
    case: str,
    *,
    timeout: float = 300.0,
    poll: float = 0.5,
) -> Seeded:
    ws = _expect(
        request("POST", "/api/workspaces", {"demo_case_id": case}), 201, what=f"{case}: load"
    )
    out = Seeded(case, int(ws["id"]))
    doc = _expect(
        request("POST", f"/api/workspaces/{out.workspace_id}/documents/sample", None),
        200,
        201,
        what=f"{case}: sample PDF",
    )
    job = _expect(
        request("POST", f"/api/documents/{doc['id']}/extractions", {"mode": "rules"}),
        200,
        202,
        what=f"{case}: extraction",
    )
    job = _wait(request, f"/api/jobs/{job['id']}", f"{case}: extraction", timeout, poll)
    if job["status"] != "succeeded":
        raise SeedError(f"{case}: extraction {job['status']}: {job.get('error')}")
    accepted = _expect(
        request("POST", f"/api/extractions/{job['result_id']}/accept", {}),
        201,
        what=f"{case}: accept",
    )
    out.invoice_id, out.route = int(accepted["invoice_id"]), accepted["route"]
    overview = _expect(
        request("GET", f"/api/invoices/{out.invoice_id}/investigations", None),
        200,
        what=f"{case}: investigations",
    )
    if not overview["investigable"]:
        return out
    modes = {o["config"]: {m["mode"]: m for m in o["modes"]} for o in overview["options"]}
    for config, mode in OFFLINE.items():
        option = modes.get(config, {}).get(mode)
        if option is None or not option["available"]:
            out.runs[config] = f"{mode} unavailable: {option['reason'] if option else 'no option'}"
            continue
        run = _expect(
            request(
                "POST",
                f"/api/invoices/{out.invoice_id}/investigations",
                {"config": config, "mode": mode},
            ),
            200,
            202,
            what=f"{case}: {config}",
        )
        run = _wait(request, f"/api/investigations/{run['id']}", f"{case}: {config}", timeout, poll)
        if run["status"] != "succeeded":
            raise SeedError(
                f"{case}: workspace {out.workspace_id}, {config} {mode} run {run['id']} "
                f"{run['status']}: {run.get('error') or 'no error detail'}"
            )
        out.runs[config] = f"{mode} succeeded"
    return out


def seed(
    request: Request,
    cases: Sequence[str] = DEFAULT_CASES,
    *,
    timeout: float = 300.0,
    poll: float = 0.5,
    report: Callable[[str], None] = print,
) -> list[Seeded]:
    meta = _expect(request("GET", "/api/meta", None), 200, what="meta")
    if meta.get("live_ai", {}).get("armed"):
        report("note: the server is armed for live AI; the seed still sends offline requests only")
    done = []
    for case in cases:
        result = seed_case(request, case, timeout=timeout, poll=poll)
        done.append(result)
        runs = ", ".join(f"{c} {s}" for c, s in result.runs.items()) or "not investigated"
        report(
            f"{case}: workspace {result.workspace_id}, invoice {result.invoice_id} "
            f"({result.route}); {runs}"
        )
    return done


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://localhost:8000", help="the running backend")
    parser.add_argument("--case", action="append", help="a demo case id (repeatable)")
    argv = list(sys.argv[1:] if argv is None else argv)
    args = parser.parse_args(argv[1:] if argv[:1] == ["--"] else argv)  # `pnpm run x -- ...`
    try:
        request = http(args.api)
        _expect(request("GET", "/api/health", None), 200, what="health")
    except (SeedError, urllib.error.URLError, OSError) as error:
        print(f"The backend is not reachable at {args.api} ({error}).", file=sys.stderr)
        print("Start it with `pnpm run dev:backend` (and `pnpm run db:up`).", file=sys.stderr)
        return 2
    try:
        seed(request, args.case or DEFAULT_CASES)
    except (SeedError, OSError) as error:
        print(f"seed failed: {error}", file=sys.stderr)
        return 1
    print(f"Done. Open http://localhost:3000/cases (API {args.api}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
