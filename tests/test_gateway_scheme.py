import asyncio

import pytest

from i_love_open_converter import gateway_scheme


@pytest.mark.parametrize(
    ("peer", "headers", "expected"),
    [
        ("172.20.0.5", [(b"x-forwarded-proto", b"https")], "https"),
        ("172.20.0.6", [(b"x-forwarded-proto", b"https")], "http"),
        ("172.20.0.5", [(b"x-forwarded-proto", b"https"), (b"x-forwarded-proto", b"http")], "http"),
    ],
)
def test_gateway_only_changes_scheme_for_one_header_from_gateway(
    monkeypatch, peer, headers, expected
):
    monkeypatch.setattr(gateway_scheme, "gateway_addresses", lambda _: frozenset({"172.20.0.5"}))
    seen = []

    async def app(scope, receive, send):
        seen.append(scope["scheme"])

    async def receive():
        return {"type": "http.disconnect"}

    async def send(message):
        pass

    middleware = gateway_scheme.GatewaySchemeMiddleware(app)
    scope = {"type": "http", "client": (peer, 50000), "scheme": "http", "headers": headers}
    asyncio.run(middleware(scope, receive, send))
    assert seen == [expected]
