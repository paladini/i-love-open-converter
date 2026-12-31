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


def test_entrypoint_covers_web_and_worker(monkeypatch):
    from i_love_open_converter import gateway_entrypoint

    called = []

    def fake_exec(binary, args):
        called.append((binary, args))
        raise RuntimeError("replaced")

    monkeypatch.setattr(gateway_entrypoint.os, "execv", fake_exec)
    monkeypatch.setattr(gateway_entrypoint.sys, "argv", ["gateway_entrypoint", "web"])
    with pytest.raises(RuntimeError, match="replaced"):
        gateway_entrypoint.main()
    assert called[-1][0] == "/app/.venv/bin/uvicorn"
    monkeypatch.setattr(gateway_entrypoint.sys, "argv", ["gateway_entrypoint", "worker"])
    with pytest.raises(RuntimeError, match="replaced"):
        gateway_entrypoint.main()
    assert called[-1][1][-1] == "i_love_open_converter.worker"
