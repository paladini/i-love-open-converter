"""Exercise the actual Essentials API, worker and browser without external networking."""

from __future__ import annotations

import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path

import pymupdf
from PIL import Image

# Test dependencies stay out of the production interpreter used by both child processes.
sys.path.append("/qa/.venv/lib/python3.14/site-packages")
from playwright.sync_api import expect, sync_playwright  # noqa: E402

ORIGIN = "http://127.0.0.1:8080"
DATA = Path("/tmp/iloc")


@contextmanager
def traced(name, *command):
    trace = Path(f"/tmp/{name}.trace")
    process = subprocess.Popen(
        [
            "strace",
            "-f",
            "-s",
            "0",
            "-e",
            "trace=connect,sendto,sendmsg,sendmmsg",
            "-o",
            str(trace),
            sys.executable,
            "-m",
            *command,
        ],
        start_new_session=True,
    )
    try:
        yield
        assert process.poll() is None, f"{name} exited early"
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGTERM)
        process.wait(timeout=10)
        lines = trace.read_text().splitlines()
        assert lines, f"Missing {name} trace"
        # The web process accepts inbound traffic, never initiates an IP connection.
        attempts = [line for line in lines if "AF_INET" in line]
        print(f"{name}: {len(attempts)} outbound IP attempts")
        assert not attempts, attempts[:3]


def wait_for_web():
    for _ in range(100):
        try:
            with urllib.request.urlopen(ORIGIN + "/healthz", timeout=1) as result:
                if result.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.1)
    raise AssertionError("Web server did not start")


def pdf(label):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((40, 80), label)
        return {"name": label + ".pdf", "mimeType": "application/pdf", "buffer": doc.tobytes()}


def convert(page, operation, files):
    page.goto(ORIGIN, wait_until="networkidle")
    page.locator(f'[data-tool="{operation}"]').click()
    page.locator("#file-input").set_input_files(files)
    if operation == "image.to_pdf":
        # Move the second photo above the first and verify that order in the PDF.
        page.locator(".file-card-controls").nth(1).locator("button").first.click()
    page.locator("#submit-button").click()
    download = page.locator("#download-button")
    expect(download).to_be_visible(timeout=15000)
    with page.expect_download() as pending:
        download.click()
    return pending.value.path().read_bytes()


def expire_jobs():
    # Advance the three synthetic jobs' deadlines instead of waiting a day.
    with sqlite3.connect(DATA / "i-love-open-converter.sqlite3") as db:
        updated = db.execute(
            "UPDATE conversion_jobs SET expires_at = '2000-01-01' WHERE state = 'succeeded'"
        )
        assert updated.rowcount == 3
        db.commit()
        for _ in range(100):
            if not db.execute("SELECT 1 FROM conversion_jobs").fetchone():
                assert not any((DATA / "jobs").iterdir())
                return
            time.sleep(0.1)
    raise AssertionError("Worker did not clean up completed jobs")


def browser_check():
    requests = []
    errors = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path="/usr/bin/chromium-headless-shell")
        context = browser.new_context(service_workers="block")
        context.on("request", lambda request: requests.append(request.url))
        context.on(
            "response",
            lambda response: (
                errors.append(response.url)
                if response.status >= 400 and response.url.startswith(ORIGIN + "/static/")
                else None
            ),
        )
        page = context.new_page()
        page.on("websocket", lambda socket: errors.append(socket.url))
        page.on("pageerror", lambda error: errors.append(str(error)))
        photo = BytesIO()
        Image.new("RGB", (120, 80), "teal").save(photo, "PNG")
        result = convert(
            page,
            "image.compress",
            [{"name": "photo.png", "mimeType": "image/png", "buffer": photo.getvalue()}],
        )
        with Image.open(BytesIO(result)) as image:
            assert image.size == (120, 80)
            image.verify()
        jpeg = BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        Image.new("RGB", (120, 80), "red").save(jpeg, "JPEG", exif=exif)
        photos = convert(
            page,
            "image.to_pdf",
            [
                {"name": "a.png", "mimeType": "image/png", "buffer": photo.getvalue()},
                {"name": "z.jpg", "mimeType": "image/jpeg", "buffer": jpeg.getvalue()},
            ],
        )
        with pymupdf.open(stream=photos, filetype="pdf") as document:
            assert [p.rect.width for p in document] == [595, 842]
            assert document[0].get_pixmap().pixel(297, 421)[0] > 240
            assert document[1].get_pixmap().pixel(421, 297)[0] < 10
        assert page.goto(ORIGIN + "/tools/scan-to-pdf").status == 404
        merged = convert(page, "pdf.merge", [pdf("first"), pdf("second")])
        with pymupdf.open(stream=merged, filetype="pdf") as document:
            assert [p.get_text().strip() for p in document] == ["first", "second"]
        # Exercise a rejected request and the missing-page path in the same browser.
        status = page.evaluate(
            """async () => (await fetch('/api/jobs', {method:'POST',body:new FormData()})).status"""
        )
        assert 400 <= status < 500
        assert page.goto(ORIGIN + "/tools/pdf-translate").status == 404
        expire_jobs()
        context.close()
        browser.close()
    assert requests and not errors, errors
    external = [url for url in requests if not url.startswith((ORIGIN + "/", "blob:", "data:"))]
    print(f"browser: {len(requests)} requests, {len(external)} external")
    assert not external, external[:3]


if __name__ == "__main__":
    assert os.getenv("DATA_DIR") == str(DATA) and not DATA.exists()
    assert {p.name for p in Path("/sys/class/net").iterdir()} == {"lo"}
    assert json.loads(Path("/app/profile-selection.json").read_text())["profile"] == "essentials"
    with traced("web", "uvicorn", "i_love_open_converter.main:app", "--port", "8080"):
        wait_for_web()
        with traced("worker", "i_love_open_converter.worker"):
            browser_check()
    print("Offline image compression, photo PDF, PDF merge, downloads, errors and expiry passed.")
