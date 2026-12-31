"""Exercise a disposable Compose installation and its offline gateway."""

import argparse
import http.client
import json
import os
import random
import shutil
import socket
import struct
import subprocess
import tempfile
import threading
import time
import uuid
import zlib
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]


def synthetic_png() -> bytes:
    width = height = 768
    pixels = random.Random(17).randbytes(width * height * 3)
    rows = b"".join(
        b"\0" + pixels[row * width * 3 : (row + 1) * width * 3] for row in range(height)
    )

    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--image-tag", default="1.9.1-essentials")
    parser.add_argument("--docker-context")
    parser.add_argument("--check-legacy", action="store_true")
    args = parser.parse_args()
    docker = ["docker"]
    if args.docker_context:
        docker += ["--context", args.docker_context]
    project = "ilocgateway" + uuid.uuid4().hex[:12]
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory(prefix="iloc gateway test ") as directory:
        folder = Path(directory)
        (folder / "docker").mkdir()
        for name in ("compose.yaml", "compose.url-access.yaml", "docker/local-gateway.conf"):
            shutil.copyfile(ROOT / name, folder / name)
        (folder / "data").mkdir()
        env = os.environ.copy()
        env.update(
            IMAGE_TAG=args.image_tag,
            APP_PORT=str(port),
            APP_BIND_ADDRESS="127.0.0.1",
            ALLOW_URL_CAPTURE="0",
        )
        if hasattr(os, "getuid"):
            env.update(PUID=str(os.getuid()), PGID=str(os.getgid()))
        compose = docker + ["compose", "-p", project, "-f", "compose.yaml"]

        def run(*parts: str, capture: bool = False) -> str:
            result = subprocess.run(
                compose + list(parts),
                cwd=folder,
                env=env,
                check=True,
                capture_output=capture,
                text=True,
            )
            return result.stdout

        def check_no_route(service: str) -> None:
            command = (
                "import errno,socket; s=socket.socket(); s.settimeout(2); "
                "r=s.connect_ex(('1.1.1.1',443)); "
                "assert r==errno.ENETUNREACH, f'Unexpected external route: {r}'"
            )
            run("exec", "-T", service, "python", "-c", command)

        def temporary_files() -> str:
            return run(
                "exec",
                "-T",
                "gateway",
                "sh",
                "-c",
                "find /tmp -type f ! -name nginx.pid",
                capture=True,
            ).strip()

        opener = build_opener(ProxyHandler({}))
        base = f"http://127.0.0.1:{port}"
        try:
            if args.check_legacy:
                # Exercise a preserved .env, not an IMAGE_TAG process override.
                (folder / ".env").write_text("IMAGE_TAG=1.9.1-essentials\n")
                old_env = env.copy()
                old_env.pop("IMAGE_TAG", None)
                result = subprocess.run(
                    compose + ["run", "--rm", "--no-deps", "--pull", "missing", "web"],
                    cwd=folder,
                    env=old_env,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                assert result.returncode != 0, "Legacy image unexpectedly started"
                assert "i_love_open_converter.gateway_entrypoint" in result.stderr, result.stderr
                (folder / ".env").unlink()
            run("up", "-d", "--wait", "--wait-timeout", "180")
            check_no_route("web")
            check_no_route("worker")
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("CONNECT", "1.1.1.1:443")
            response = conn.getresponse()
            assert response.status == 405
            response.read()
            conn.close()
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "http://1.1.1.1/")
            response = conn.getresponse()
            assert response.status == 400
            response.read()
            conn.close()
            body = (
                b'--local\r\nContent-Disposition: form-data; name="operation"\r\n\r\n'
                b"image.convert\r\n"
                b'--local\r\nContent-Disposition: form-data; name="options"\r\n\r\n'
                b'{"format":"PNG"}\r\n'
                b'--local\r\nContent-Disposition: form-data; name="files"; filename="pixel.png"\r\n'
                b"Content-Type: image/png\r\n\r\n" + synthetic_png() + b"\r\n--local--\r\n"
            )
            result: dict[str, object] = {}

            def upload() -> None:
                try:
                    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
                    connection.putrequest("POST", "/api/jobs")
                    connection.putheader("Content-Type", "multipart/form-data; boundary=local")
                    connection.putheader("Content-Length", str(len(body)))
                    connection.endheaders()
                    for start in range(0, len(body), 32768):
                        connection.send(body[start : start + 32768])
                        time.sleep(0.01)
                    response = connection.getresponse()
                    result["status"] = response.status
                    result["body"] = response.read()
                    connection.close()
                except Exception as exc:
                    result["error"] = exc

            sender = threading.Thread(target=upload)
            sender.start()
            try:
                samples = 0
                while sender.is_alive():
                    assert not temporary_files(), "Gateway retained upload data"
                    samples += 1
                    time.sleep(0.1)
            finally:
                sender.join(timeout=40)
            assert not sender.is_alive(), "Upload did not finish"
            assert samples > 0, "Upload was not observed"
            assert result.get("status") == 202, result
            uploaded = result["body"]
            assert isinstance(uploaded, bytes)
            job = str(uuid.UUID(json.loads(uploaded)["job_id"]))
            url = base + "/api/jobs/" + job
            for _ in range(60):
                with opener.open(url, timeout=5) as response:
                    state = json.load(response)["state"]
                if state == "succeeded":
                    break
                assert state != "failed", "Synthetic conversion failed"
                time.sleep(1)
            else:
                raise TimeoutError("Synthetic conversion timed out")
            with opener.open(url + "/download", timeout=10) as response:
                assert response.read(8) == b"\x89PNG\r\n\x1a\n"
                count = 0
                while data := response.read(32768):
                    count += len(data)
                    if count % (32768 * 8) == 0:
                        assert not temporary_files(), "Gateway retained download data"
                    time.sleep(0.005)
                assert count > 1024 * 1024, "Expected a large download"
            logs = run("logs", "--no-color", "gateway", capture=True)
            assert job not in logs, "Gateway logged a private job URL"
            assert not temporary_files(), "Gateway retained temporary files"
            run("stop")
            assert (folder / "data" / "i-love-open-converter.sqlite3").is_file()
            run("up", "-d", "--pull", "never", "--wait", "--wait-timeout", "180")
            with opener.open(url + "/download", timeout=10) as response:
                assert response.read(8) == b"\x89PNG\r\n\x1a\n"
            # Compose assigns the recreated web a new address. Gateway DNS must recover.
            run("up", "-d", "--no-deps", "--force-recreate", "web")
            for _ in range(45):
                try:
                    with opener.open(base + "/healthz", timeout=2) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("Gateway did not recover after web replacement")
            check_no_route("web")
            with opener.open(url + "/download", timeout=10) as response:
                assert response.read(8) == b"\x89PNG\r\n\x1a\n"
            print("Gateway, offline routes, conversion, restart and web replacement passed")
        finally:
            subprocess.run(
                compose + ["down", "-v", "--remove-orphans"], cwd=folder, env=env, check=True
            )


if __name__ == "__main__":
    main()
