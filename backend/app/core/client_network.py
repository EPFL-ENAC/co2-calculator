"""Refuse clients outside the institution network (#3196).

The host sits on a public load balancer, so the frontend can show an info
page to clients off the institution network. The API must stay closed to
them. The load balancer knows the networks: it sets a header to TRUE for an
inside client and to another value for an outside one, and it replaces a
header that the client sends.

Raw ASGI, like RequestOriginMiddleware, so streaming responses pass through.
"""

from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


def is_outside(headers: list[tuple[bytes, bytes]], name: bytes) -> bool:
    """True if the header has a value and is not exactly one TRUE.

    No header is a call that did not pass the load balancer: the kubelet,
    another pod or a private load balancer. The NetworkPolicies keep
    other callers away from the pods. An empty value counts as no header,
    because nginx cannot tell the two apart.
    """
    values = [value.strip().lower() for key, value in headers if key == name]
    values = [value for value in values if value]
    return bool(values) and values != [b"true"]


class ClientNetworkMiddleware:
    """403 for an outside client. No header name turns the check off."""

    def __init__(self, app: ASGIApp, internal_header: str) -> None:
        self.app = app
        # ASGI header names are lower-case bytes.
        self.header = internal_header.strip().lower().encode("latin-1")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        refused = (
            scope["type"] in ("http", "websocket")
            and bool(self.header)
            and is_outside(scope["headers"], self.header)
        )
        if not refused:
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            # A close before the accept: the server refuses the handshake.
            await receive()
            await send({"type": "websocket.close", "code": 1008})
            return
        response = JSONResponse(
            status_code=403,
            content={"detail": "Client network not allowed"},
        )
        await response(scope, receive, send)
