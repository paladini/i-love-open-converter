"""Trust forwarded scheme only from the Docker gateway, not arbitrary peers."""

import socket
import time
from functools import lru_cache

from starlette.types import ASGIApp, Receive, Scope, Send


@lru_cache(maxsize=2)
def gateway_addresses(epoch: int) -> frozenset[str]:
    del epoch
    try:
        return frozenset(str(info[4][0]) for info in socket.getaddrinfo("gateway", 8080))
    except OSError:
        return frozenset()


class GatewaySchemeMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            peer = scope.get("client")
            schemes = [
                value for key, value in scope["headers"] if key.lower() == b"x-forwarded-proto"
            ]
            if (
                peer
                and peer[0] in gateway_addresses(int(time.monotonic() // 5))
                and schemes in ([b"http"], [b"https"])
            ):
                scope = {**scope, "scheme": schemes[0].decode("ascii")}
        await self.app(scope, receive, send)
