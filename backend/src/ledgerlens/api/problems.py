"""RFC 9457 problem details: every API error is ``application/problem+json`` with a stable
``code`` (M7.1, ADR-0012).

Raised as ``DemoError`` by the services (or ``ApiProblem`` by a route), and mapped here. Request
validation errors become ``validation_failed`` with the failing locations, unknown routes
``not_found``, and anything unexpected ``internal_error`` with no internal detail: exception
text is logged by type only, never returned. Framework HTTP errors keep their own status and
headers (e.g. ``Allow`` on a 405): the body's ``status`` always equals the response's.
"""

import logging
from http import HTTPStatus
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from starlette.exceptions import HTTPException

from ledgerlens.demo.errors import DemoError

logger = logging.getLogger(__name__)

MEDIA_TYPE = "application/problem+json"
TYPE_BASE = "https://ledgerlens.local/problems/"

# code -> (HTTP status, title)
CODES: dict[str, tuple[int, str]] = {
    "bad_request": (400, "The request could not be read"),
    "not_found": (404, "Not found"),
    "method_not_allowed": (405, "Method not allowed"),
    "validation_failed": (422, "The request is not valid"),
    "unsupported_media": (415, "Only PDF files are accepted"),
    "file_too_large": (413, "The file is too large"),
    "too_many_pages": (422, "The PDF has too many pages"),
    "sample_unavailable": (409, "This case has no sample PDF"),
    "workspace_read_only": (409, "This workspace holds data from before workspaces"),
    "job_in_progress": (409, "A job for this target is already in progress"),
    "recording_unavailable": (409, "No recorded run exists for this document"),
    "recording_mismatch": (409, "The recording does not match this document"),
    "live_disabled": (403, "Live AI is not armed"),
    "live_confirmation_required": (400, "A live run must be confirmed"),
    "live_result_exists": (409, "A live result already exists"),
    "budget_exhausted": (409, "The live AI budget is exhausted"),
    "provider_unavailable": (503, "The live provider is not configured"),
    "already_accepted": (409, "Already accepted"),
    "not_matched": (409, "This invoice has no match outcome"),
    "not_investigable": (409, "This invoice cannot be investigated"),
    "mode_unavailable": (422, "This configuration does not run in that mode"),
    "investigation_unavailable": (409, "The investigation cannot run in this workspace"),
    "not_reviewable": (409, "This recommendation cannot be reviewed"),
    "nothing_to_accept": (422, "There is no valid invoice to accept"),
    "stored_file_damaged": (500, "A stored file no longer matches its hash"),
    "internal_error": (500, "Internal error"),
}


# Framework (Starlette) HTTP errors by status; any other status keeps itself as "http_error".
FRAMEWORK_CODES = {
    400: "bad_request",
    404: "not_found",
    405: "method_not_allowed",
    413: "file_too_large",
    415: "unsupported_media",
}


class ProblemError(BaseModel):
    loc: list[str | int]
    msg: str
    type: str


class Problem(BaseModel):
    type: str = Field(examples=[f"{TYPE_BASE}live-disabled"])
    title: str
    status: int
    code: str = Field(examples=["live_disabled"])
    detail: str
    instance: str | None = None
    job_id: int | None = Field(default=None, description="The job concerned, if any")
    errors: list[ProblemError] | None = Field(default=None, description="validation_failed only")


class ApiProblem(Exception):
    def __init__(self, code: str, detail: str, *, job_id: int | None = None) -> None:
        super().__init__(detail)
        self.code, self.detail, self.job_id = code, detail, job_id


def problem(
    code: str,
    detail: str,
    *,
    instance: str | None = None,
    job_id: int | None = None,
    errors: list[ProblemError] | None = None,
    status: int | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    known, title = CODES.get(code, CODES["internal_error"])
    if status is None:
        status = known
    elif code not in CODES:
        title = HTTPStatus(status).phrase
    body = Problem(
        type=TYPE_BASE + code.replace("_", "-"),
        title=title,
        status=status,
        code=code,
        detail=detail,
        instance=instance,
        job_id=job_id,
        errors=errors,
    )
    return JSONResponse(
        body.model_dump(mode="json", exclude_none=True),
        status_code=status,
        media_type=MEDIA_TYPE,
        headers=headers,
    )


def responses(*codes: str) -> dict[int | str, dict[str, Any]]:
    """The ``responses`` of a route: each listed code's status, documented as a Problem."""
    statuses = sorted({CODES[c][0] for c in (*codes, "validation_failed", "internal_error")})
    return {
        status: {
            "model": Problem,
            "description": ", ".join(c for c, (s, _) in CODES.items() if s == status),
        }
        for status in statuses
    }


def use_problem_media_type(schema: dict[str, Any]) -> dict[str, Any]:
    """FastAPI documents a response model as application/json; problems are problem+json."""
    for path in schema.get("paths", {}).values():
        for operation in path.values():
            for status, response in operation.get("responses", {}).items():
                content = response.get("content", {})
                if str(status)[0] in "45" and "application/json" in content:
                    response["content"] = {MEDIA_TYPE: content["application/json"]}
    return schema


def install(app: FastAPI) -> None:
    async def demo_error(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, DemoError | ApiProblem)  # noqa: S101 (registered for these only)
        return problem(exc.code, exc.detail, instance=request.url.path, job_id=exc.job_id)

    async def validation_error(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, RequestValidationError)  # noqa: S101
        errors = [
            ProblemError(loc=list(e.get("loc", ())), msg=str(e.get("msg", "")), type=e["type"])
            for e in exc.errors()
        ]  # the rejected input is not echoed back
        return problem(
            "validation_failed",
            "the request does not match its schema",
            instance=request.url.path,
            errors=errors,
        )

    async def http_error(request: Request, exc: Exception) -> JSONResponse:
        assert isinstance(exc, HTTPException)  # noqa: S101
        status = exc.status_code
        code = FRAMEWORK_CODES.get(status, "http_error" if status < 500 else "internal_error")
        detail = {
            "bad_request": "the request body could not be read (e.g. a malformed multipart form)",
            "not_found": "no such resource",
            "method_not_allowed": "this method is not allowed here",
        }.get(code, HTTPStatus(status).phrase)
        return problem(
            code,
            detail,
            instance=request.url.path,
            status=status,
            headers=dict(exc.headers) if exc.headers else None,
        )

    async def unexpected(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "unhandled error", extra={"path": request.url.path, "error": type(exc).__name__}
        )
        return problem("internal_error", "an unexpected error occurred", instance=request.url.path)

    app.add_exception_handler(DemoError, demo_error)
    app.add_exception_handler(ApiProblem, demo_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(Exception, unexpected)
