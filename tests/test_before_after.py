from __future__ import annotations

from io import BytesIO

import pytest
from PIL import Image

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _png(size):
    buffer = BytesIO()
    Image.new("RGB", size, (40, 120, 210)).save(buffer, format="PNG")
    return buffer.getvalue()


def _run(serve_app, settings, *, originals, result_size, result_name="out.png", language="en"):
    """Open the app, stub the job API, submit images and yield the page on success."""
    result_bytes = _png(result_size)
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script(
            f"localStorage.setItem('i-love-open-converter-language', '{language}')"
        )

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                route.fulfill(status=202, json={"job_id": "job", "status_url": "/api/jobs/job"})
            elif request.url.endswith("/download"):
                route.fulfill(status=200, body=result_bytes, content_type="image/png")
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "input_size_bytes": sum(len(item) for item in originals),
                        "files": [{"name": result_name, "size_bytes": len(result_bytes)}],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="image.resize"]').click()
            page.locator("#file-input").set_input_files(
                [
                    {"name": f"in{index}.png", "mimeType": "image/png", "buffer": data}
                    for index, data in enumerate(originals)
                ]
            )
            page.locator("#width").fill("200")
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            yield page
        finally:
            context.close()
            browser.close()


def test_before_after_slider_is_shown_for_a_single_resized_image(serve_app, settings):
    for page in _run(serve_app, settings, originals=[_png((400, 200))], result_size=(200, 100)):
        expect(page.locator("#compare")).to_be_visible()
        expect(page.locator("#compare-caption")).to_contain_text("400 × 200 px")
        expect(page.locator("#compare-caption")).to_contain_text("200 × 100 px")
        expect(page.locator(".compare-tag-before")).to_have_text("Before")
        expect(page.locator(".compare-tag-after")).to_have_text("After")
        stage = page.locator("#compare-stage")
        assert stage.evaluate("el => el.style.getPropertyValue('--position')") == "50%"
        slider = page.locator("#compare-range")
        slider.focus()
        page.keyboard.press("ArrowRight")
        assert stage.evaluate("el => el.style.getPropertyValue('--position')") == "51%"
        slider.fill("20")
        assert stage.evaluate("el => el.style.getPropertyValue('--position')") == "20%"
        assert slider.get_attribute("aria-label") == "Compare before and after"


def test_before_after_slider_follows_pointer_drag(serve_app, settings):
    for page in _run(serve_app, settings, originals=[_png((400, 200))], result_size=(200, 100)):
        stage = page.locator("#compare-stage")
        stage.scroll_into_view_if_needed()
        box = stage.bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] / 2)
        page.mouse.down()
        page.mouse.move(box["x"] + box["width"] * 0.8, box["y"] + box["height"] / 2)
        page.mouse.up()
        position = float(stage.evaluate("el => el.style.getPropertyValue('--position')")[:-1])
        assert 75 <= position <= 85


def test_before_after_slider_is_localized(serve_app, settings):
    for page in _run(
        serve_app,
        settings,
        originals=[_png((400, 200))],
        result_size=(200, 100),
        language="pt-BR",
    ):
        expect(page.locator(".compare-tag-before")).to_have_text("Antes")
        expect(page.locator(".compare-tag-after")).to_have_text("Depois")
        assert page.locator("#compare-range").get_attribute("aria-label") == (
            "Comparar antes e depois"
        )


def test_before_after_slider_is_skipped_when_aspect_ratio_changes(serve_app, settings):
    for page in _run(serve_app, settings, originals=[_png((400, 200))], result_size=(200, 200)):
        expect(page.locator("#download-button")).to_be_visible()
        expect(page.locator("#compare")).to_be_hidden()


def test_before_after_slider_is_skipped_for_batches(serve_app, settings):
    for page in _run(
        serve_app,
        settings,
        originals=[_png((400, 200)), _png((400, 200))],
        result_size=(200, 100),
        result_name="converted-files.zip",
    ):
        expect(page.locator("#download-button")).to_be_visible()
        expect(page.locator("#compare")).to_be_hidden()


def test_before_after_slider_is_cleared_on_reset(serve_app, settings):
    for page in _run(serve_app, settings, originals=[_png((400, 200))], result_size=(200, 100)):
        expect(page.locator("#compare")).to_be_visible()
        page.locator("#reset-button").click()
        assert page.locator("#compare-before").get_attribute("src") is None
        assert page.locator("#compare-after").get_attribute("src") is None
