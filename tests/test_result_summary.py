from __future__ import annotations

import pytest

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _run_compression(
    serve_app, settings, pdf_bytes, status_payload, language="en", operation="pdf.compress"
):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script(
            f"localStorage.setItem('i-love-open-converter-language', '{language}')"
        )

        def stub_job_api(route):
            if route.request.method == "POST":
                route.fulfill(
                    status=202,
                    json={"job_id": "job", "status_url": "/api/jobs/job"},
                )
            else:
                route.fulfill(status=200, json=status_payload)

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator(f'[data-tool="{operation}"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "in.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            yield page
        finally:
            context.close()
            browser.close()


def _payload(before, after):
    return {
        "state": "succeeded",
        "input_size_bytes": before,
        "files": [{"name": "out.pdf", "size_bytes": after}],
        "download_url": "/api/jobs/job/download",
    }


def test_compression_summary_shows_percentage_and_sizes(serve_app, settings, pdf_bytes):
    for page in _run_compression(
        serve_app, settings, pdf_bytes, _payload(4 * 1024 * 1024, 1024 * 1024)
    ):
        summary = page.locator("#result-summary")
        expect(summary).to_be_visible()
        expect(page.locator("#result-summary-headline")).to_have_text("75% smaller")
        expect(page.locator("#result-summary-detail")).to_contain_text("4.0 MB → 1.0 MB")
        assert summary.evaluate("el => el.dataset.kind") == "saved"
        assert summary.evaluate("el => el.style.getPropertyValue('--saved')") == "75%"


def test_compression_summary_is_localized(serve_app, settings, pdf_bytes):
    for page in _run_compression(
        serve_app, settings, pdf_bytes, _payload(4 * 1024 * 1024, 1024 * 1024), language="pt-BR"
    ):
        expect(page.locator("#result-summary-headline")).to_have_text("75% menor")
        expect(page.locator("#result-summary-detail")).to_contain_text("economia de")


def test_compression_summary_is_honest_when_there_is_no_gain(serve_app, settings, pdf_bytes):
    for page in _run_compression(serve_app, settings, pdf_bytes, _payload(1000, 1200)):
        expect(page.locator("#result-summary-headline")).to_have_text("No size reduction")
        expect(page.locator("#result-summary-detail")).to_contain_text("keep the original")
        assert page.locator("#result-summary").evaluate("el => el.dataset.kind") == "none"


def test_compression_summary_marks_tiny_savings(serve_app, settings, pdf_bytes):
    for page in _run_compression(serve_app, settings, pdf_bytes, _payload(100000, 99900)):
        expect(page.locator("#result-summary-headline")).to_have_text("Less than 1% smaller")


def test_compression_summary_hidden_without_input_size(serve_app, settings, pdf_bytes):
    payload = _payload(0, 10)
    del payload["input_size_bytes"]
    for page in _run_compression(serve_app, settings, pdf_bytes, payload):
        expect(page.locator("#result-summary")).to_be_hidden()
        expect(page.locator("#download-button")).to_be_visible()


def test_non_compression_tools_do_not_show_summary(serve_app, settings, pdf_bytes):
    for page in _run_compression(
        serve_app, settings, pdf_bytes, _payload(4096, 1024), operation="pdf.rotate"
    ):
        expect(page.locator("#result-summary")).to_be_hidden()
