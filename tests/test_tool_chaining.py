from __future__ import annotations

from dataclasses import replace
from io import BytesIO

import pytest
from PIL import Image

from i_love_open_converter.worker import process_one_job

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright


def _png() -> bytes:
    buffer = BytesIO()
    Image.new("RGB", (120, 80), (40, 120, 210)).save(buffer, format="PNG")
    return buffer.getvalue()


@pytest.mark.parametrize(
    ("lang", "hint", "expiry"),
    [
        ("en", "extract it on your device", "Available until"),
        ("pt-BR", "extraia os arquivos no seu dispositivo", "Disponível até"),
    ],
)
def test_zip_guidance(serve_app, settings, lang, hint, expiry):
    settings = replace(settings, allowed_operations="image.compress")
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page(viewport={"width": 360, "height": 760})
        page.goto(base_url, wait_until="networkidle")
        page.locator("#language").select_option(lang)
        page.locator('[data-tool="image.compress"]').press("Enter")
        page.locator("#file-input").set_input_files(
            [{"name": f"{i}.png", "mimeType": "image/png", "buffer": _png()} for i in range(2)]
        )
        with page.expect_response(lambda r: r.url.endswith("/api/jobs") and r.status == 202):
            page.locator("#submit-button").press("Enter")
        assert process_one_job(settings)
        bar = page.locator("#next-tools-bar")
        expect(bar).to_contain_text(hint)
        expect(bar.locator("a, button")).to_have_count(0)
        expect(page.locator(".result-retention")).to_contain_text(expiry)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        with page.expect_download() as pending:
            page.locator("#download-button").press("Enter")
        assert pending.value.suggested_filename.endswith(".zip")
        page.once("dialog", lambda d: d.accept())
        page.locator(".result-retention button").press("Enter")
        expect(bar).to_be_hidden()
        expect(page.locator("#download-button")).not_to_be_visible()
        browser.close()


def test_continue_with_another_tool_chaining(serve_app, settings, pdf_bytes):
    png_bytes = _png()

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script("localStorage.setItem('i-love-open-converter-language', 'en')")

        current_download = {"bytes": pdf_bytes, "mime": "application/pdf", "name": "compressed.pdf"}

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                route.fulfill(status=202, json={"job_id": "job", "status_url": "/api/jobs/job"})
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body=current_download["bytes"],
                    content_type=current_download["mime"],
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "input_size_bytes": 4096,
                        "files": [
                            {
                                "name": current_download["name"],
                                "size_bytes": len(current_download["bytes"]),
                            }
                        ],
                        "download_url": "/api/jobs/job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")

            # 1. PDF output suggests PDF tools and chains in-page to pdf.rotate
            page.locator('[data-tool="pdf.compress"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "input.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )
            page.locator("#submit-button").click()
            bar = page.locator("#next-tools-bar")
            expect(bar).to_be_visible()
            expect(bar.locator('[data-next-tool="pdf.compress"]')).to_have_count(0)
            expect(bar.locator('[data-next-tool="pdf.rotate"]')).to_be_visible()
            expect(bar.locator('[data-next-tool="pdf.protect"]')).to_be_visible()

            bar.locator('[data-next-tool="pdf.rotate"]').click()
            expect(page.locator("#converter-title")).to_have_text("Rotate PDF")
            expect(page.locator("#selected-file-name")).to_contain_text("compressed.pdf")

            # 2. Image output suggests image tools
            current_download.update({"bytes": png_bytes, "mime": "image/png", "name": "small.png"})
            page.locator('[data-tool="image.compress"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "photo.png", "mimeType": "image/png", "buffer": png_bytes}]
            )
            page.locator("#submit-button").click()
            expect(bar).to_be_visible()
            expect(bar.locator('[data-next-tool="image.resize"]')).to_be_visible()
            expect(bar.locator('[data-next-tool="image.to_pdf"]')).to_be_visible()

            # 3. ZIP batch output explains the manual handoff
            current_download.update(
                {"bytes": b"PK", "mime": "application/zip", "name": "converted-files.zip"}
            )
            page.locator("#submit-button").click()
            expect(page.locator("#job-result")).to_be_visible()
            expect(bar).to_contain_text("Download the ZIP")
            expect(bar.locator("a, button")).to_have_count(0)

            # 4. Cross-page handoff from PDF Compress -> /tools/pdf-protect via IndexedDB
            current_download.update(
                {"bytes": pdf_bytes, "mime": "application/pdf", "name": "handoff.pdf"}
            )
            page.locator('[data-tool="pdf.compress"]').click()
            page.locator("#file-input").set_input_files(
                [{"name": "input.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )
            page.locator("#submit-button").click()
            expect(bar).to_be_visible()
            bar.locator('[data-next-tool="pdf.protect"]').click()
            page.wait_for_url("**/tools/pdf-protect")
            expect(page.locator("#filename")).to_have_text("handoff.pdf")
            expect(page.locator("#options")).to_be_visible()

            # Reloading clears the consumed handoff
            page.reload(wait_until="networkidle")
            expect(page.locator("#filename")).to_have_text("")
        finally:
            context.close()
            browser.close()


def test_compatible_output_matrix_covers_supported_outputs(serve_app, settings):
    expected = {
        "document.pdf": ["pdf.rotate", "pdf.split", "pdf.watermark", "pdf.protect"],
        "photo.jpg": ["image.resize", "image.crop", "image.compress", "image.to_pdf"],
        "photo.webp": ["image.resize", "image.crop", "image.compress", "image.to_pdf"],
        "animation.gif": ["image.convert", "image.to_pdf"],
        "graphic.svg": ["image.from_svg"],
        "report.docx": ["office.word_to_pdf"],
        "budget.xlsx": ["office.excel_to_pdf"],
        "slides.pptx": ["office.powerpoint_to_pdf"],
        "archive.zip": [],
        "notes.md": [],
    }

    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        try:
            page.goto(base_url, wait_until="networkidle")
            matrix = page.evaluate(
                """expectedFiles => Object.fromEntries(
                  Object.keys(expectedFiles).map(name => [
                    name,
                    window.ToolChaining.suggestNextTools(
                      name,
                      name.endsWith('.pdf') ? 'pdf.compress' : null
                    )
                      .map(item => item.tool),
                  ])
                )""",
                expected,
            )
            assert matrix == expected
            assert all(len(suggestions) <= 4 for suggestions in matrix.values())
        finally:
            browser.close()


def test_handoff_is_single_use_and_expires(serve_app, settings):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        try:
            page.goto(base_url, wait_until="networkidle")
            outcome = page.evaluate(
                """async () => {
                  const realNow = Date.now;
                  let now = realNow();
                  try {
                    Date.now = () => now;
                    await window.ToolChaining.saveHandoff(
                      new File(['first'], 'first.pdf', {type:'application/pdf'})
                    );
                    const first = await window.ToolChaining.consumeHandoff();
                    const second = await window.ToolChaining.consumeHandoff();
                    await window.ToolChaining.saveHandoff(
                      new File(['near-boundary'], 'near-boundary.pdf', {type:'application/pdf'})
                    );
                    now += 5 * 60 * 1000 - 1;
                    const nearBoundary = await window.ToolChaining.consumeHandoff();
                    const afterNearBoundary = await window.ToolChaining.consumeHandoff();
                    await window.ToolChaining.saveHandoff(
                      new File(['expired'], 'expired.pdf', {type:'application/pdf'})
                    );
                    now += 5 * 60 * 1000;
                    const atExpiry = await window.ToolChaining.consumeHandoff();
                    const afterExpiry = await window.ToolChaining.consumeHandoff();
                    return {
                      first: first?.name,
                      second: second?.name ?? null,
                      nearBoundary: nearBoundary?.name ?? null,
                      afterNearBoundary: afterNearBoundary?.name ?? null,
                      atExpiry: atExpiry?.name ?? null,
                      afterExpiry: afterExpiry?.name ?? null
                    };
                  } finally {
                    Date.now = realNow;
                  }
                }"""
            )
            assert outcome == {
                "first": "first.pdf",
                "second": None,
                "nearBoundary": "near-boundary.pdf",
                "afterNearBoundary": None,
                "atExpiry": None,
                "afterExpiry": None,
            }
        finally:
            browser.close()


def test_handoff_fallback_keeps_manual_actions(serve_app, settings, pdf_bytes):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                route.fulfill(
                    status=202,
                    json={"job_id": "fallback-job", "status_url": "/api/jobs/fallback-job"},
                )
            elif request.url.endswith("/download"):
                route.fulfill(status=503, body=b"unavailable")
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "ready.pdf", "size_bytes": len(pdf_bytes)}],
                        "download_url": "/api/jobs/fallback-job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(base_url, wait_until="networkidle")
            page.locator('[data-tool="pdf.compress"]').click()
            page.locator("#file-input").set_input_files(
                {"name": "source.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator("#submit-button").click()
            bar = page.locator("#next-tools-bar")
            expect(bar).to_be_visible()
            bar.locator('[data-next-tool="pdf.rotate"]').click()

            expect(page).to_have_url(f"{base_url}/?tool=pdf.compress")
            expect(page.locator("#download-button")).to_be_visible()
            expect(bar.locator(".next-tool-manual-fallback")).to_be_visible()
            expect(bar.locator('a[href="/?tool=pdf.rotate"]')).to_be_visible()
        finally:
            context.close()
            browser.close()


def test_dedicated_file_handoff_is_same_origin(serve_app, settings, pdf_bytes):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        page.add_init_script("localStorage.setItem('i-love-open-converter-language', 'en')")
        requested_urls = []
        page.on("request", lambda request: requested_urls.append(request.url))

        def stub_job_api(route):
            request = route.request
            if request.method == "POST":
                route.fulfill(
                    status=202, json={"job_id": "docx-job", "status_url": "/api/jobs/docx-job"}
                )
            elif request.url.endswith("/download"):
                route.fulfill(
                    status=200,
                    body=b"docx",
                    content_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "succeeded",
                        "files": [{"name": "editable.docx", "size_bytes": 4}],
                        "download_url": "/api/jobs/docx-job/download",
                    },
                )

        try:
            page.route("**/api/jobs**", stub_job_api)
            page.goto(f"{base_url}/tools/pdf-to-word", wait_until="networkidle")
            page.locator("#file").set_input_files(
                {"name": "source.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            page.locator("#submit").click()
            expect(page.locator("#result-filename")).to_have_text("editable.docx")
            next_tools = page.locator("#next-tools-bar")
            expect(next_tools.locator('[data-next-tool="office.word_to_pdf"]')).to_be_visible()

            next_tools.locator('[data-next-tool="office.word_to_pdf"]').click()
            page.wait_for_url("**/tools/office-to-pdf/word")
            expect(page.locator("#office-filename")).to_have_text("editable.docx")
            assert all(url.startswith(base_url) for url in requested_urls)
        finally:
            context.close()
            browser.close()


def test_restricted_catalog_deep_links_and_chaining(serve_app, settings, pdf_bytes):
    config = replace(settings, allowed_operations="pdf.edit_text,pdf.protect,image.resize")
    with serve_app(config) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        try:
            page = browser.new_page()
            page.goto(f"{base_url}/?tool=image.convert")
            expect(page.locator("#converter-panel")).to_be_hidden()
            expect(page.locator(".tool-card")).to_have_count(3)
            expect(page.locator(".starter-action")).to_have_count(0)
            assert page.evaluate(
                "() => ToolChaining.suggestNextTools('image.png', 'image.convert').map(t => t.tool)"
            ) == ["image.resize"]
            page.goto(f"{base_url}/tools/pdf-protect")
            assert (
                page.evaluate("() => ToolChaining.suggestNextTools('result.pdf', 'pdf.protect')")
                == []
            )
            page.goto(f"{base_url}/tools/pdf-edit")
            page.locator("#file").set_input_files(
                {"name": "sample.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}
            )
            expect(page.locator("#mode-add-content")).to_be_hidden()
            expect(page.locator("#existing-text-controls")).to_be_visible()
            expect(page.locator("#mode-existing-text")).to_have_attribute("aria-pressed", "true")
        finally:
            browser.close()
