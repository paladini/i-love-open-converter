"""Exercise the staged Windows runtime using a disposable synthetic image."""

import os
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import expect, sync_playwright


def exercise(url):
    parts = urlsplit(url)
    assert parts.hostname == "127.0.0.1" and parts.fragment
    origin = f"http://{parts.netloc}"
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        api = page.request
        page.set_default_timeout(15000)
        assert api.get(origin + "/healthz").status == 403
        assert api.post(origin + "/enter", headers={"X-Launch-Key": "wrong"}).status == 403
        external = []

        def route_request(route):
            if route.request.url.startswith(origin + "/"):
                route.continue_()
            else:
                external.append(urlsplit(route.request.url).hostname)
                route.abort()

        page.route("**/*", route_request)
        page.goto(url)
        page.wait_for_url(origin + "/")
        expect(page.locator("#language")).to_be_visible()
        assert api.get(origin + "/healthz").status == 200
        assert api.get(origin + "/healthz", headers={"Host": "test.invalid"}).status == 403
        assert page.evaluate("document.cookie").find("iloc_") == -1
        assert api.get(origin + "/healthz", headers={"Origin": "https://example.com"}).status == 403
        assert api.post(origin + "/enter", headers={"X-Launch-Key": parts.fragment}).status == 403
        page.locator('[data-tool="image.convert"]').click()
        image = BytesIO()
        Image.new("RGB", (120, 80), "blue").save(image, "PNG")
        page.locator("#file-input").set_input_files(
            {"name": "test.png", "mimeType": "image/png", "buffer": image.getvalue()}
        )
        page.locator("#output-format").select_option("JPEG")
        page.locator("#submit-button").click()
        link = page.locator("#download-button")
        expect(link).to_be_visible(timeout=10000)
        with page.expect_download() as download:
            link.click()
        with Image.open(download.value.path()) as result:
            assert result.format == "JPEG" and result.size == (120, 80)
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator(".result-retention button").click()
        expect(link).to_be_hidden()
        assert not external, external
        browser.close()


def main():
    root = Path(sys.argv[1]).resolve()
    with TemporaryDirectory() as temp:
        env = {**os.environ, "LOCALAPPDATA": temp}
        with subprocess.Popen(
            [root / "python.exe", "-IB", root / "launch.py", "--manual"],
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                assert proc.stdout is not None
                url = proc.stdout.readline().strip()
                assert url.startswith("http://127.0.0.1:")
                duplicate = subprocess.run(
                    [root / "python.exe", "-IB", root / "launch.py", "--manual"],
                    env=env,
                    capture_output=True,
                    input="\n",
                    text=True,
                    timeout=20,
                )
                assert duplicate.returncode == 2 and "previous instance" in duplicate.stderr
                exercise(url)
            finally:
                try:
                    proc.communicate("\n", timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    raise
            assert proc.returncode == 0
    size = sum(path.stat().st_size for path in root.rglob("*") if path.is_file())
    print(f"PASS. Uncompressed bundle: {size:,} bytes")


if __name__ == "__main__":
    main()
