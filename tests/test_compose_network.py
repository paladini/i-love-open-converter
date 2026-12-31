import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCKER = shutil.which("docker")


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


def test_compose_config_renders_default_and_explicit_web_bind_address():
    docker = DOCKER
    if docker is None:
        pytest.skip("Docker Compose CLI is unavailable")

    version = subprocess.run(
        [docker, "compose", "version"], capture_output=True, check=False, text=True
    )
    if version.returncode != 0:
        pytest.skip("Docker Compose CLI is unavailable")

    def render_config(bind_address: str | None) -> dict:
        environment = os.environ.copy()
        environment.pop("APP_BIND_ADDRESS", None)
        environment.pop("APP_PORT", None)
        with tempfile.TemporaryDirectory() as temporary_directory:
            env_file = Path(temporary_directory) / "compose.env"
            env_file.write_text(
                "APP_PORT=8080\n"
                if bind_address is None
                else f"APP_PORT=8080\nAPP_BIND_ADDRESS={bind_address}\n",
                encoding="utf-8",
            )
            result = subprocess.run(
                [
                    docker,
                    "compose",
                    "--env-file",
                    str(env_file),
                    "--file",
                    str(ROOT / "compose.yaml"),
                    "config",
                    "--format",
                    "json",
                ],
                capture_output=True,
                check=False,
                cwd=ROOT,
                env=environment,
                text=True,
            )
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    default_config = render_config(None)
    override_config = render_config("192.168.1.20")

    assert "ports" not in default_config["services"]["web"]
    assert default_config["services"]["gateway"]["ports"][0]["host_ip"] == "127.0.0.1"
    assert override_config["services"]["gateway"]["ports"][0]["host_ip"] == "192.168.1.20"
    assert set(default_config["services"]["web"]["networks"]) == {"private"}
    assert default_config["networks"]["private"]["internal"] is True
    assert set(default_config["services"]["gateway"]["networks"]) == {"private", "ingress"}
    assert default_config["services"]["gateway"]["read_only"] is True
    assert default_config["services"]["worker"]["network_mode"] == "none"
    assert override_config["services"]["worker"]["network_mode"] == "none"


def test_url_access_overlay_explicitly_attaches_web_to_ingress():
    docker = DOCKER
    if docker is None:
        pytest.skip("Docker Compose CLI is unavailable")
    result = subprocess.run(
        [
            docker,
            "compose",
            "-f",
            "compose.yaml",
            "-f",
            "compose.url-access.yaml",
            "config",
            "--format",
            "json",
        ],
        capture_output=True,
        check=False,
        cwd=ROOT,
        text=True,
    )
    if result.returncode != 0 and "not a docker command" in result.stderr:
        pytest.skip("Docker Compose CLI is unavailable")
    assert result.returncode == 0, result.stderr
    config = json.loads(result.stdout)
    assert set(config["services"]["web"]["networks"]) == {"private", "ingress"}
    assert config["services"]["worker"]["network_mode"] == "none"


def test_gateway_forwarded_scheme_has_explicit_tls_overlay():
    base = (ROOT / "docker/local-gateway.conf").read_text(encoding="utf-8")
    tls = (ROOT / "docker/local-gateway-https.conf").read_text(encoding="utf-8")
    assert "proxy_set_header X-Forwarded-Proto $scheme;" in base
    assert tls == base.replace(
        "proxy_set_header X-Forwarded-Proto $scheme;",
        "proxy_set_header X-Forwarded-Proto https;",
    )
    overlay = (ROOT / "compose.https-proxy.yaml").read_text(encoding="utf-8")
    assert "docker/local-gateway-https.conf:/etc/nginx/nginx.conf:ro" in overlay
