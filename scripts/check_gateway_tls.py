import argparse
import base64
import http.client
import http.server
import os
import pathlib
import shutil
import socket
import ssl
import subprocess
import tempfile
import threading
import uuid

parser = argparse.ArgumentParser()
parser.add_argument("--image-tag", default="ci-gateway-current")
parser.add_argument("--docker-context")
args = parser.parse_args()
docker = ["docker"] + (["--context", args.docker_context] if args.docker_context else [])
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
root = pathlib.Path.cwd()
png = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)
body = (
    b'--local\r\nContent-Disposition: form-data; name="operation"\r\n\r\nimage.convert\r\n'
    b'--local\r\nContent-Disposition: form-data; name="options"\r\n\r\n{"format":"JPEG"}\r\n'
    b'--local\r\nContent-Disposition: form-data; name="files"; filename="pixel.png"\r\n'
    b"Content-Type: image/png\r\n\r\n" + png + b"\r\n--local--\r\n"
)

with tempfile.TemporaryDirectory(prefix="iloc tls ") as td:
    p = pathlib.Path(td)
    (p / "docker").mkdir()
    (p / "data").mkdir()
    for n in [
        "compose.yaml",
        "compose.https-proxy.yaml",
        "docker/local-gateway.conf",
        "docker/local-gateway-https.conf",
    ]:
        shutil.copy(root / n, p / n)
    env = dict(
        os.environ,
        IMAGE_TAG=args.image_tag,
        APP_PORT=str(port),
        COMPOSE_PROJECT_NAME="iloctls" + uuid.uuid4().hex[:12],
        APP_BIND_ADDRESS="127.0.0.1",
    )
    if hasattr(os, "getuid"):
        env.update(PUID=str(os.getuid()), PGID=str(os.getgid()))

    def run(*args):
        subprocess.run(
            docker + ["compose", "-f", "compose.yaml", *args], cwd=p, env=env, check=True
        )

    def post(c, header):
        c.request(
            "POST",
            "/api/jobs",
            body,
            {"Content-Type": "multipart/form-data; boundary=local", "X-Forwarded-Proto": header},
        )
        r = c.getresponse()
        data = r.read()
        cookie = r.getheader("Set-Cookie", "")
        assert r.status == 202, (r.status, data)
        c.close()
        return cookie

    try:
        run("up", "-d", "--wait", "--wait-timeout", "180")
        a = post(http.client.HTTPConnection("127.0.0.1", port, timeout=10), "https")
        assert "Secure" not in a, a
        run("down", "-v")
        run("-f", "compose.https-proxy.yaml", "up", "-d", "--wait", "--wait-timeout", "180")
        config = p / "openssl.cnf"
        config.write_text("[req]\ndistinguished_name=dn\nprompt=no\n[dn]\nCN=localhost\n")
        subprocess.run(
            [
                "openssl",
                "req",
                "-x509",
                "-newkey",
                "rsa:2048",
                "-nodes",
                "-keyout",
                str(p / "key.pem"),
                "-out",
                str(p / "cert.pem"),
                "-days",
                "1",
                "-config",
                str(config),
            ],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )

        class Proxy(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                c = http.client.HTTPConnection("127.0.0.1", port, timeout=20)
                c.request(
                    "POST",
                    self.path,
                    raw,
                    {"Content-Type": self.headers["Content-Type"], "X-Forwarded-Proto": "http"},
                )
                r = c.getresponse()
                data = r.read()
                self.send_response(r.status)
                self.send_header("Set-Cookie", r.getheader("Set-Cookie", ""))
                self.end_headers()
                self.wfile.write(data)
                c.close()

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Proxy)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(p / "cert.pem", p / "key.pem")
        server.socket = ctx.wrap_socket(server.socket, server_side=True)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            b = post(
                http.client.HTTPSConnection(
                    "127.0.0.1",
                    server.server_port,
                    context=ssl._create_unverified_context(),
                    timeout=20,
                ),
                "http",
            )
            assert "Secure" in b, b
            print("PASS HTTP forged HTTPS rejected and TLS proxy secure cookie")
        finally:
            server.shutdown()
            server.server_close()
            thread.join()
    finally:
        run("down", "-v")
