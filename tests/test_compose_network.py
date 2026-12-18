from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_compose_web_bind_defaults_to_loopback_and_documents_opt_in():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert '"${APP_BIND_ADDRESS:-127.0.0.1}:${APP_PORT:-8080}:8080"' in compose
    worker = compose.split("\n  worker:\n", maxsplit=1)[1]
    assert "network_mode: none" in worker

    for filename in ("README.md", "README.pt-BR.md"):
        content = (ROOT / filename).read_text(encoding="utf-8")
        assert "127.0.0.1" in content
        assert "APP_BIND_ADDRESS=192.168.1.20" in content
        assert "http://web:8080" in content
        assert "reverse proxy" in content.lower() or "proxy reverso" in content.lower()

    security = (ROOT / "SECURITY.md").read_text(encoding="utf-8")
    assert "127.0.0.1" in security
    assert "APP_BIND_ADDRESS" in security
    assert "28.0.0" in security
    assert "http://web:8080" in security
