from __future__ import annotations

import json
import re
from io import BytesIO
from threading import Event, Thread

import pymupdf
import pytest
from PIL import Image

from i_love_open_converter.worker import process_one_job

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _png(color: tuple[int, int, int]) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (80, 60), color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_scan_layout_is_localized_and_submitted_with_order_and_rotation(serve_app, settings):
    submitted_options: list[dict[str, object]] = []
    submitted_filenames: list[str] = []
    stop_worker = Event()

    def run_worker():
        while not stop_worker.is_set():
            if not process_one_job(settings):
                stop_worker.wait(0.05)

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        worker = Thread(target=run_worker, daemon=True)
        worker.start()
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def capture_job_request(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                match = re.search(r'name="options"\r\n\r\n(.*?)\r\n--', body, re.S)
                assert match
                submitted_options.append(json.loads(match.group(1)))
                submitted_filenames.extend(re.findall(r'filename="([^"]+)"', body))
            route.continue_()

        try:
            page.route("**/api/jobs**", capture_job_request)
            page.goto(f"{base_url}/tools/scan-to-pdf", wait_until="networkidle")
            expect(page.locator('label[for="page-size"]')).to_contain_text("Page size")
            page.select_option("#language", "pt-BR")
            expect(page.locator('label[for="page-size"]')).to_contain_text("Tamanho da página")
            page.select_option("#language", "en")
            expect(page.locator('label[for="page-size"]')).to_contain_text("Page size")
            expect(page.locator('label[for="page-orientation"]')).to_contain_text("Orientation")
            expect(page.locator('label[for="page-margin"]')).to_contain_text("Margins")
            assert page.locator("#page-size").input_value() == "a4"
            assert page.locator("#page-orientation").input_value() == "auto"
            assert page.locator("#page-margin").input_value() == "standard"
            page.locator("#page-size").select_option("letter")
            page.locator("#page-orientation").select_option("portrait")
            page.locator("#page-margin").select_option("none")
            page.locator("#page-input").set_input_files(
                [
                    {"name": "first.png", "mimeType": "image/png", "buffer": _png((220, 30, 30))},
                    {"name": "second.png", "mimeType": "image/png", "buffer": _png((30, 180, 30))},
                ]
            )
            pages = page.locator("#scan-pages li")
            expect(pages).to_have_count(2)
            pages.nth(0).locator('button[aria-label="Rotate page"]').click()
            pages.nth(1).locator('button[aria-label="Move page up"]').click()
            expect(pages.nth(0)).to_contain_text("second.png")
            expect(pages.nth(1)).to_contain_text("first.png")

            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible(timeout=5000)
            assert submitted_options == [
                {
                    "page_size": "letter",
                    "orientation": "portrait",
                    "margin": "none",
                    "rotations": [0, 90],
                    "scan_pages": [
                        {"cleanup": False, "preset": "color", "corners": None},
                        {"cleanup": False, "preset": "color", "corners": None},
                    ],
                }
            ]
            assert submitted_filenames == ["second.png", "first.png"]
            with page.expect_download() as download_info:
                page.locator("#download").click()
            with pymupdf.open(download_info.value.path()) as document:
                assert document.page_count == 2
                assert (document[0].rect.width, document[0].rect.height) == (612, 792)
                first_rect = document[0].get_image_rects(document[0].get_images(full=True)[0][0])[0]
                second_rect = document[1].get_image_rects(document[1].get_images(full=True)[0][0])[
                    0
                ]
                assert first_rect.width / first_rect.height == pytest.approx(4 / 3)
                assert second_rect.width / second_rect.height == pytest.approx(3 / 4)
        finally:
            context.close()
            browser.close()
            stop_worker.set()
            worker.join(timeout=5)
