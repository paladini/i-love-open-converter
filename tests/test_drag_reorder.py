from __future__ import annotations

import json
import re
from io import BytesIO

import pytest
from PIL import Image

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _png(color: tuple[int, int, int]) -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (60, 60), color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_drag_reorder_images_to_pdf_and_submit_order(serve_app, settings):
    posted_filenames: list[str] = []
    posted_options: list[dict[str, object]] = []

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                posted_filenames.extend(re.findall(r'filename="([^"]+)"', body))
                options_match = re.search(r'name="options"\r\n\r\n(.*?)\r\n--', body, re.S)
                if options_match:
                    posted_options.append(json.loads(options_match.group(1)))
                route.fulfill(status=202, json={"job_id": "job", "status_url": "/api/jobs/job"})
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "merged.pdf", "size_bytes": 1200}],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="image.to_pdf"]').click()
            expect(page.locator('label[for="image-pdf-page-size"]')).to_contain_text("Page size")
            expect(page.locator("#image-pdf-page-size")).to_be_visible()
            assert page.locator("#image-pdf-page-size").input_value() == "a4"
            assert page.locator("#image-pdf-orientation").input_value() == "auto"
            assert page.locator("#image-pdf-margin").input_value() == "standard"
            page.select_option("#language", "pt-BR")
            expect(page.locator('label[for="image-pdf-page-size"]')).to_contain_text(
                "Tamanho da página"
            )
            page.select_option("#language", "en")
            expect(page.locator('label[for="image-pdf-page-size"]')).to_contain_text("Page size")
            page.locator("#image-pdf-page-size").select_option("letter")
            page.locator("#image-pdf-orientation").select_option("landscape")
            page.locator("#image-pdf-margin").select_option("none")
            page.locator("#file-input").set_input_files(
                [
                    {"name": "one.png", "mimeType": "image/png", "buffer": _png((200, 30, 30))},
                    {"name": "two.png", "mimeType": "image/png", "buffer": _png((30, 200, 30))},
                    {"name": "three.png", "mimeType": "image/png", "buffer": _png((30, 30, 200))},
                ]
            )
            items = page.locator("#selected-file-name li")
            expect(items).to_have_count(3)
            items.nth(0).scroll_into_view_if_needed()
            items.nth(2).scroll_into_view_if_needed()

            first_box = items.nth(0).bounding_box()
            assert first_box is not None
            third_box = items.nth(2).bounding_box()
            assert third_box is not None
            page.mouse.move(
                first_box["x"] + first_box["width"] / 2,
                first_box["y"] + first_box["height"] / 2,
            )
            page.mouse.down()
            page.mouse.move(
                third_box["x"] + third_box["width"] / 2,
                third_box["y"] + third_box["height"] / 2,
                steps=8,
            )
            page.mouse.up()

            expect(items.nth(0)).to_contain_text("two.png")
            expect(items.nth(1)).to_contain_text("three.png")
            expect(items.nth(2)).to_contain_text("one.png")

            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert posted_filenames == ["two.png", "three.png", "one.png"]
            assert posted_options == [
                {"page_size": "letter", "orientation": "landscape", "margin": "none"}
            ]
        finally:
            context.close()
            browser.close()


def test_keyboard_reorder_and_remove_in_pdf_merge(serve_app, settings, pdf_bytes):
    posted_filenames: list[str] = []

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                body = request.post_data or ""
                posted_filenames.extend(re.findall(r'filename="([^"]+)"', body))
                route.fulfill(status=202, json={"job_id": "job", "status_url": "/api/jobs/job"})
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "merged.pdf", "size_bytes": 1200}],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="pdf.merge"]').click()
            page.locator("#file-input").set_input_files(
                [
                    {"name": "alpha.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                    {"name": "beta.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                    {"name": "gamma.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes},
                ]
            )
            items = page.locator("#selected-file-name li")
            expect(items).to_have_count(3)

            # Remove middle item and move first down
            items.nth(1).locator(".file-remove-item").click()
            expect(items).to_have_count(2)
            items.nth(0).locator(".file-card-controls button").nth(1).click()

            expect(items.nth(0)).to_contain_text("gamma.pdf")
            expect(items.nth(1)).to_contain_text("alpha.pdf")

            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            assert posted_filenames == ["gamma.pdf", "alpha.pdf"]
        finally:
            context.close()
            browser.close()
