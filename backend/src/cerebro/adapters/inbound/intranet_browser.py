"""The intranet edition's browser JSON API: the owner at ``restricted``, with no authentication (ADR I-0001).

Mirrors ``browser_api.py`` without passwords, sessions, CSRF tokens or cookies; the drift guard fails when that file
changes. In place of the ``SameSite`` cookie, every request must carry ``X-Cerebro-Request: 1`` (which another
origin cannot send without a preflight nobody answers) and a ``Sec-Fetch-Site`` that is present must say the request
is not cross-site. ``browser_http`` checks ``Host`` and ``Origin`` before this app is reached; mutations here also
require the ``Origin``.
"""

import json
import re

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from mcp.server.transport_security import RequestBodyLimitMiddleware
from starlette.datastructures import Headers
from starlette.middleware.base import RequestResponseEndpoint
from starlette.responses import JSONResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from cerebro.adapters.inbound.diagnostics import log_failure
from cerebro.adapters.inbound.input_limits import MAX_INPUT_BYTES
from cerebro.application.errors import NoteReadError
from cerebro.domain.access import AccessCeiling, AccessContext
from cerebro.domain.enums import Sensitivity
from cerebro.domain.errors import InvalidValueError

REQUEST_HEADER = "x-cerebro-request"
_NO_STORE = {"Cache-Control": "no-store"}
_OWN_SITES = (["same-origin"], ["none"])
# Exactly one note segment: a note whose id is "changes" stays an ordinary note read.
_NOTE_HISTORY = re.compile(r"/api/notes/[^/]+/changes")


def cross_site(headers: Headers) -> bool:
    """Whether the browser says the request comes from elsewhere. Absent over plain HTTP and outside browsers."""
    values = headers.getlist("sec-fetch-site")
    return bool(values) and values not in _OWN_SITES


class _BodyLimit:
    """Reject GET/HEAD bodies at the first nonempty frame and bound other requests before routing."""

    def __init__(self, app: ASGIApp) -> None:
        self._read = RequestBodyLimitMiddleware(app, max_body_size=0)
        self._write = RequestBodyLimitMiddleware(app, max_body_size=MAX_INPUT_BYTES)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        read = scope["type"] == "http" and scope["method"] in {"GET", "HEAD"}
        limiter = self._read if read else self._write
        await limiter(scope, receive, send)


def _route(request: Request) -> str:
    """The matched route's template (``/api/notes/{note_id}``), never the raw path."""
    path = getattr(request.scope.get("route"), "path", None)
    return path if isinstance(path, str) else "unmatched route"


def _error(status: int, message: str) -> JSONResponse:
    return JSONResponse({"error": message}, status_code=status, headers=_NO_STORE)


def _header(request: Request, name: str) -> str | None:
    values = request.headers.getlist(name)
    return values[0] if len(values) == 1 else None


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError
    return fields


def _invalid_number(value: str) -> object:
    raise ValueError("invalid JSON number")


def _check_json(body: bytes) -> None:
    value = json.loads(body.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_number)
    # Refuse lone surrogates, non-finite numbers and nested input outside the bounded write schema.
    json.dumps(value, ensure_ascii=False, allow_nan=False).encode("utf-8")
    pending = [(value, 0)]
    while pending:
        entry, depth = pending.pop()
        if depth > 8:
            raise ValueError("excessive JSON depth")
        if isinstance(entry, dict):
            pending.extend((item, depth + 1) for item in entry.values())
        elif isinstance(entry, list):
            pending.extend((item, depth + 1) for item in entry)


def intranet_browser_api(origin: str) -> FastAPI:
    """The app the read, history and edit routes are installed on. ``origin`` is the configured browser origin."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, redirect_slashes=False)
    ctx = AccessContext.for_owner(AccessCeiling(Sensitivity.RESTRICTED))

    @app.middleware("http")
    async def admit(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if len(request.scope["query_string"]) > 8192:
            return _error(422, "Invalid request.")
        path = request.scope["path"]
        # The rules below compare the decoded path, while the router's end anchor also matches before a final line
        # break. No route or note id contains a control character, so such a path is refused before either sees it.
        if any(ord(char) < 32 or ord(char) == 127 for char in path):
            return _error(422, "Invalid request.")
        if cross_site(request.headers) or _header(request, REQUEST_HEADER) != "1":
            return _error(403, "Access denied.")
        mutation = request.method not in {"GET", "HEAD"}
        if mutation and _header(request, "origin") != origin:
            return _error(403, "Access denied.")
        request.state.ctx = ctx
        # Saving a note and checking a draft of it carry the note: both follow the write rules.
        note_write = path.startswith("/api/notes/") and request.method in {"PUT", "POST"}
        history = path == "/api/changes" or path.startswith("/api/changes/")
        history = history or bool(_NOTE_HISTORY.fullmatch(path))
        if note_write or history:
            if request.scope["query_string"] and (
                not history or len(request.query_params.getlist("cursor")) != 1 or len(request.query_params) != 1
            ):
                return _error(422, "Invalid request.")
            if mutation:
                media = _header(request, "content-type")
                if not media or media.lower() not in {"application/json", "application/json; charset=utf-8"}:
                    return _error(415, "JSON required.")
                try:
                    _check_json(await request.body())
                except ValueError, RecursionError:
                    return _error(422, "Invalid request.")
        return await call_next(request)

    app.add_middleware(_BodyLimit)

    @app.middleware("http")
    async def responses(request: Request, call_next: RequestResponseEndpoint) -> Response:
        try:
            response = await call_next(request)
        except NoteReadError as exc:
            log_failure(f"{request.method} {_route(request)}", exc)
            return _error(503, "Some note files need attention: open Health.")
        except Exception as exc:
            # Only the route template and the exception class are logged: messages may carry note fields.
            log_failure(f"{request.method} {_route(request)}", exc)
            return _error(503, "Service unavailable.")
        if response.status_code == 413:
            if request.method in {"GET", "HEAD"}:
                return _error(422, "Invalid request.")
            return _error(413, "Request body too large.")
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    @app.exception_handler(InvalidValueError)
    async def invalid_input(request: Request, exc: Exception) -> Response:
        return _error(422, "Invalid request.")

    return app
