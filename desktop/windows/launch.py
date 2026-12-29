"""Interactive Windows-only developer launcher for a restricted image catalog."""

import argparse
import hashlib
import json
import msvcrt
import os
import secrets
import socket
import sys
import threading
import time
from pathlib import Path

TOOLS = "image.compress,image.resize,image.convert"
HOST = "127.0.0.1"
BOOTSTRAP = """<!doctype html><html lang="en"><meta charset="utf-8">
<title>I Love Open Converter</title><p>Opening local tools…</p>
<script>
const key = location.hash.slice(1);
history.replaceState(null, "", "/");
fetch("/enter", {method:"POST", headers:{"X-Launch-Key":key}})
  .then(response => {
    if (response.ok) location.replace("/");
    else document.querySelector("p").textContent = "Please restart I Love Open Converter.";
  });
</script></html>"""


def local_only(event, args):
    if event in {"socket.connect", "socket.sendto", "socket.getaddrinfo"}:
        address = args[0] if event == "socket.getaddrinfo" else args[1]
        host = address[0] if isinstance(address, tuple) else address
        if host != HOST:
            raise PermissionError("External networking disabled")


def desktop_app(settings, port):
    from fastapi import Request
    from fastapi.responses import HTMLResponse, Response

    from i_love_open_converter.main import create_app

    app = create_app(settings)
    host = f"{HOST}:{port}"
    origin = f"http://{host}"
    key = secrets.token_urlsafe()
    url = f"{origin}/open#{key}"
    cookie = f"iloc_{port}"
    session = secrets.token_urlsafe()

    @app.middleware("http")
    async def authorize(request: Request, call_next):
        nonlocal key
        if request.headers.get("host") != host or request.headers.get("origin", origin) != origin:
            return Response(status_code=403)
        if request.url.path == "/open" and request.method == "GET":
            response = HTMLResponse(BOOTSTRAP)
        elif request.url.path == "/enter" and request.method == "POST":
            supplied = request.headers.get("x-launch-key", "")
            if not key or not secrets.compare_digest(supplied.encode(), key.encode()):
                return Response(status_code=403)
            key = None
            response = Response(status_code=204)
            response.set_cookie(cookie, session, httponly=True, samesite="strict")
        elif secrets.compare_digest(request.cookies.get(cookie, "").encode(), session.encode()):
            response = await call_next(request)
        else:
            return Response(status_code=403)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    return app, url


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--manual", action="store_true")
    parser.add_argument("--hours", type=int, choices=[1, 4, 24], default=1)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    for path, digest in json.loads((root / "assets.json").read_text("utf-8")).items():
        if hashlib.sha256((root / path).read_bytes()).hexdigest() != digest:
            raise RuntimeError("Damaged application files. Rebuild the package.")
    os.environ["FASTAPI_OTEL_AUTO_CONFIGURE"] = "false"
    os.environ["OTEL_SDK_DISABLED"] = "true"
    sys.addaudithook(local_only)
    from i_love_open_converter.config import Settings

    settings = Settings(
        max_files_per_job=5,
        max_file_size_mb=20,
        max_total_upload_mb=50,
        data_dir=Path(os.environ["LOCALAPPDATA"]) / "ILOC-Prototype" / "jobs-data",
        allowed_operations=TOOLS,
        job_retention_hours=args.hours,
    )
    if args.verify:
        from PIL import Image

        from i_love_open_converter.main import create_app

        Image.init()
        app = create_app(settings)
        if set(app.state.enabled_operations.split(",")) != set(TOOLS.split(",")):
            raise RuntimeError("Unexpected catalog")
        return

    settings.prepare()
    with (settings.data_dir / "instance.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            parser.error("Close the previous instance before launching again.")
        serve(settings, args)


def serve(settings, args):
    import uvicorn

    from i_love_open_converter.database import verify_worker_policy
    from i_love_open_converter.worker import recover_interrupted_jobs, run_worker

    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind((HOST, 0))
        port = listener.getsockname()[1]
        app, url = desktop_app(settings, port)
        config = uvicorn.Config(
            app,
            host=HOST,
            port=port,
            access_log=False,
            proxy_headers=False,
            ws="none",
            log_level="warning",
        )
        server = uvicorn.Server(config)
        thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]})
        thread.start()
        stop = threading.Event()
        worker = threading.Thread(target=run_worker, args=(settings,), kwargs={"stop_event": stop})
        try:
            while not server.started:
                if not thread.is_alive():
                    raise RuntimeError("Unable to start the local converter.")
                time.sleep(0.05)
            verify_worker_policy(settings.database_path, frozenset(TOOLS.split(",")))
            recover_interrupted_jobs(settings)
            worker.start()
            if args.manual:
                print(url, flush=True)
            else:
                os.startfile(url)
            print(f"Results expire after {args.hours} h. Cleanup runs while open.")
            print(f"Resultados expiram em {args.hours} h. Limpeza enquanto aberto.")
            input("Press Enter to stop / Pressione Enter para encerrar.\n")
        finally:
            server.should_exit = True
            stop.set()
            thread.join()
            if worker.is_alive():
                worker.join()


if __name__ == "__main__":
    main()
