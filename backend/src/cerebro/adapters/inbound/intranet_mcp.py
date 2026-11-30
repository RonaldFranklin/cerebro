"""The intranet edition's ``/mcp``: ``mcp_http`` behind a wrapper that learns the client's name (ADR I-0001).

``http_app`` is used as it is, so its authentication order, limits and refusals apply. The transport is stateless,
while handshake revisions declare ``clientInfo`` only in ``initialize``; the answer to it therefore carries an
``Mcp-Session-Id`` of the form ``<name>.<random>``, which the client repeats. Nothing is stored. The header is removed
before ``http_app``, which accepts no sessions. The name identifies a client and authenticates nothing.
"""

import contextlib
import secrets
from collections.abc import Callable, Mapping
from contextvars import ContextVar

from mcp import types
from mcp.server.transport_security import RequestBodyLimitMiddleware
from starlette.datastructures import Headers, MutableHeaders
from starlette.requests import Request
from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from cerebro.adapters.inbound.input_limits import MAX_INPUT_BYTES
from cerebro.adapters.inbound.mcp_http import _BEARER, decode_frame, http_app
from cerebro.adapters.inbound.mcp_tools import MCPTools
from cerebro.application.dto import AuthenticateTokenRequest
from cerebro.application.use_case import AnonymousUseCase
from cerebro.application.use_cases.authenticate_static_token import StaticTokenRequest, client_name
from cerebro.domain.access import AccessCeiling, AccessContext

_SESSION_HEADER = b"mcp-session-id"
# The declared name of the request being served. Threads and tasks started for the request inherit it.
_CLIENT: ContextVar[object] = ContextVar("cerebro_intranet_client", default=None)


class _Authentication:
    """What ``http_app`` calls, with the current request's client name added."""

    def __init__(self, authenticate: AnonymousUseCase[StaticTokenRequest, AccessContext]) -> None:
        self._authenticate = authenticate

    def execute(self, request: AuthenticateTokenRequest) -> AccessContext:
        return self._authenticate.execute(StaticTokenRequest(request.secret, request.listener, _CLIENT.get()))


def _field(value: object, key: str) -> object:
    return value.get(key) if isinstance(value, dict) else None


def _declared(message: Mapping[str, object] | None, session: list[str]) -> object:
    """The request envelope wins over ``initialize``, and both over the session header."""
    if message is not None:
        params = message.get("params")
        sources = [_field(_field(params, "_meta"), types.CLIENT_INFO_META_KEY)]
        if message.get("method") == "initialize":
            sources.append(_field(params, "clientInfo"))
        for info in sources:
            if isinstance(name := _field(info, "name"), str):
                return name
    if len(session) == 1:
        return session[0].partition(".")[0]
    return None


def intranet_mcp(
    tools: MCPTools,
    authenticate: AnonymousUseCase[StaticTokenRequest, AccessContext],
    listeners: Mapping[int, AccessCeiling],
    observe: Callable[[AccessContext], None] | None = None,
) -> ASGIApp:
    ceilings = dict(listeners)
    inner = http_app(tools, _Authentication(authenticate), ceilings, observe)

    def accepted(scope: Scope) -> bool:
        values = Headers(scope=scope).getlist("authorization")
        credential = _BEARER.fullmatch(values[0]) if len(values) == 1 else None
        server = scope.get("server")
        ceiling = ceilings.get(server[1]) if server else None
        if credential is None or ceiling is None:
            return False
        try:
            authenticate.execute(StaticTokenRequest(credential[1], ceiling, None))
        except Exception:
            return False  # ``http_app`` authenticates again, and reports the refusal or the failure.
        return True

    async def handle(scope: Scope, receive: Receive, send: Send) -> None:
        # As in ``http_app``, nothing of an unauthenticated request is parsed.
        if not accepted(scope):
            await inner(scope, receive, send)
            return
        if scope["method"] in {"GET", "DELETE"}:
            # A client holding a session id opens a stream and ends the session; there is neither. Not counted.
            await Response(status_code=405, headers={"Allow": "POST"})(scope, receive, send)
            return
        message: dict[str, object] | None = None
        replay = receive
        if scope["method"] == "POST":
            body = await Request(scope, receive).body()
            with contextlib.suppress(ValueError, RecursionError):  # ``http_app`` refuses such a body.
                message = decode_frame(body)
            sent = False

            async def replay() -> Message:
                nonlocal sent
                if sent:
                    return await receive()
                sent = True
                return {"type": "http.request", "body": body, "more_body": False}

        name = _declared(message, Headers(scope=scope).getlist("mcp-session-id"))
        forwarded = {**scope, "headers": [(k, v) for k, v in scope["headers"] if k.lower() != _SESSION_HEADER]}
        initializing = message is not None and message.get("method") == "initialize"

        async def answer(reply: Message) -> None:
            if initializing and reply["type"] == "http.response.start" and reply["status"] == 200:
                session = f"{client_name(name)}.{secrets.token_hex(16)}"
                MutableHeaders(scope=reply)["Mcp-Session-Id"] = session
            await send(reply)

        previous = _CLIENT.set(name)
        try:
            await inner(forwarded, replay, answer)
        finally:
            _CLIENT.reset(previous)

    limited = RequestBodyLimitMiddleware(handle, MAX_INPUT_BYTES)

    async def app(scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http" and scope["path"] == "/mcp":
            await limited(scope, receive, send)
        else:
            await inner(scope, receive, send)  # lifespan, and 404 for other paths

    return app
