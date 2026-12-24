"""A bound on every request body, enforced while it streams (M7.1 review).

FastAPI parses a multipart form (spooling the file to disk) before the upload handler can check
its size, so the handler's own 10 MiB check comes too late to stop a huge request. This ASGI
middleware refuses a body larger than ``MAX_REQUEST_BYTES`` (the 10 MiB file limit plus room for
the form's own overhead) before parsing: at once when ``Content-Length`` says so, and otherwise
as soon as the streamed bytes pass the bound. The refusal is a ``file_too_large`` problem (413).
The exact file-size and page checks stay in the handler.
"""

from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from ledgerlens.api.problems import problem
from ledgerlens.demo.storage import MAX_BYTES

MAX_REQUEST_BYTES = MAX_BYTES + 256 * 1024
DETAIL = f"the request body is larger than {MAX_REQUEST_BYTES} bytes"


class BodyLimit:
    def __init__(self, app: ASGIApp, max_bytes: int = MAX_REQUEST_BYTES) -> None:
        self.app, self.max_bytes = app, max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        refusal = problem("file_too_large", DETAIL, instance=scope.get("path"))
        length = dict(scope.get("headers", [])).get(b"content-length")
        if length is not None and length.isdigit() and int(length) > self.max_bytes:
            await refusal(scope, receive, send)
            return
        state: dict[str, Any] = {"received": 0, "exceeded": False, "started": False}

        async def limited_receive() -> Message:
            if state["exceeded"]:  # never hand the application more of an oversized body
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                state["received"] += len(message.get("body", b""))
                if state["received"] > self.max_bytes:
                    state["exceeded"] = True
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            if state["exceeded"]:  # replace whatever the application answered with the 413
                if message["type"] == "http.response.start" and not state["started"]:
                    state["started"] = True
                    await refusal(scope, receive, send)
                return
            await send(message)

        try:
            await self.app(scope, limited_receive, guarded_send)
        except Exception:
            if not state["exceeded"]:
                raise
        if state["exceeded"] and not state["started"]:
            state["started"] = True
            await refusal(scope, receive, send)
