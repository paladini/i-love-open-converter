import pytest

playwright_api = pytest.importorskip(
    "playwright.sync_api", reason="install the dev group to run browser tests"
)
expect = playwright_api.expect
sync_playwright = playwright_api.sync_playwright
OCR_RECOMMENDATION_TOOLS = [
    ("pdf-to-word", "pdf.to_word"),
    ("pdf-to-excel", "pdf.to_excel"),
    ("pdf-to-markdown", "pdf.to_markdown"),
    ("pdf-summary", "pdf.summary"),
    ("pdf-translate", "pdf.translate"),
]


@pytest.mark.parametrize(
    ("tool", "operation"),
    OCR_RECOMMENDATION_TOOLS,
)
def test_scan_recommendation_enables_existing_ocr_without_reupload(
    serve_app, settings, pdf_bytes, tool, operation
):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        submitted = []

        def inspect_pdf(route):
            route.fulfill(
                status=200,
                json={"page_count": 2, "has_selectable_text": False},
            )

        def jobs(route):
            if route.request.method == "POST":
                submitted.append(route.request.post_data or "")
                route.fulfill(
                    status=202,
                    json={"job_id": "job", "status_url": "/api/jobs/job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={"state": "succeeded", "download_url": "/api/jobs/job/download"},
                )

        try:
            page.route("**/api/pdf/pages", inspect_pdf)
            page.route("**/api/jobs**", jobs)
            page.goto(f"{base_url}/tools/{tool}", wait_until="networkidle")
            page.locator("#file").set_input_files(
                [{"name": "scanned.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )

            recommendation = page.locator(".ocr-recommendation")
            expect(recommendation).to_be_visible()
            expect(page.locator("#submit")).to_be_enabled()
            page.locator("#ocr-recommendation-enable").click()
            expect(page.locator("#ocr")).to_be_checked()
            expect(page.locator("#ocr-language-control")).to_be_visible()
            expect(page.locator("#filename")).to_have_text("scanned.pdf")

            page.locator("#ocr-language").select_option("por")
            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible(timeout=5000)

            assert len(submitted) == 1
            assert f"{operation}" in submitted[0]
            assert '"ocr":true' in submitted[0]
            assert '"language":"por"' in submitted[0]
            assert "scanned.pdf" in submitted[0]
        finally:
            browser.close()


@pytest.mark.parametrize(
    ("tool", "operation", "has_selectable_text"),
    [
        (tool, operation, has_selectable_text)
        for tool, operation in OCR_RECOMMENDATION_TOOLS
        for has_selectable_text in (True, None)
    ],
)
def test_scan_recommendation_is_suppressed_without_a_negative_detection(
    serve_app, settings, pdf_bytes, tool, operation, has_selectable_text
):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        submitted = []

        def inspect_pdf(route):
            route.fulfill(
                status=200,
                json={"page_count": 2, "has_selectable_text": has_selectable_text},
            )

        def jobs(route):
            if route.request.method == "POST":
                submitted.append(route.request.post_data or "")
                route.fulfill(
                    status=202,
                    json={"job_id": "job", "status_url": "/api/jobs/job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={"state": "succeeded", "download_url": "/api/jobs/job/download"},
                )

        try:
            page.route("**/api/pdf/pages", inspect_pdf)
            page.route("**/api/jobs**", jobs)
            page.goto(f"{base_url}/tools/{tool}", wait_until="networkidle")
            page.locator("#file").set_input_files(
                [{"name": "document.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )

            expect(page.locator(".ocr-recommendation")).to_be_hidden()
            expect(page.locator("#submit")).to_be_enabled()
            expect(page.locator("#ocr")).not_to_be_checked()
            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible(timeout=5000)
            assert len(submitted) == 1
            assert operation in submitted[0]
            assert '"ocr":true' not in submitted[0]
        finally:
            browser.close()


@pytest.mark.parametrize(("tool", "operation"), OCR_RECOMMENDATION_TOOLS)
def test_continue_without_ocr_clears_a_manual_ocr_selection(
    serve_app, settings, pdf_bytes, tool, operation
):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()
        submitted = []

        def inspect_pdf(route):
            route.fulfill(
                status=200,
                json={"page_count": 2, "has_selectable_text": False},
            )

        def jobs(route):
            if route.request.method == "POST":
                submitted.append(route.request.post_data or "")
                route.fulfill(
                    status=202,
                    json={"job_id": "job", "status_url": "/api/jobs/job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={"state": "succeeded", "download_url": "/api/jobs/job/download"},
                )

        try:
            page.route("**/api/pdf/pages", inspect_pdf)
            page.route("**/api/jobs**", jobs)
            page.goto(f"{base_url}/tools/{tool}", wait_until="networkidle")
            page.locator("#file").set_input_files(
                [{"name": "scanned.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )

            recommendation = page.locator(".ocr-recommendation")
            expect(recommendation).to_be_visible()
            page.locator("#ocr").check()
            page.locator("#ocr-recommendation-continue").click()
            expect(recommendation).to_be_hidden()
            expect(page.locator("#ocr")).not_to_be_checked()
            expect(page.locator("#ocr-language-control")).to_be_hidden()

            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible(timeout=5000)
            assert len(submitted) == 1
            assert operation in submitted[0]
            assert '"ocr":true' not in submitted[0]
        finally:
            browser.close()


@pytest.mark.parametrize(("tool", "_operation"), OCR_RECOMMENDATION_TOOLS)
def test_recommendation_respects_ocr_page_limit_without_blocking_conversion(
    serve_app, settings, pdf_bytes, tool, _operation
):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()

        def jobs(route):
            if route.request.method == "POST":
                route.fulfill(
                    status=202,
                    json={"job_id": "job", "status_url": "/api/jobs/job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={"state": "succeeded", "download_url": "/api/jobs/job/download"},
                )

        try:
            page.route("**/api/jobs**", jobs)
            page.route(
                "**/api/pdf/pages",
                lambda route: route.fulfill(
                    status=200,
                    json={"page_count": 21, "has_selectable_text": False},
                ),
            )
            page.goto(f"{base_url}/tools/{tool}", wait_until="networkidle")
            page.locator("#file").set_input_files(
                [{"name": "long-scan.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )

            expect(page.locator(".ocr-recommendation")).to_be_visible()
            expect(page.locator(".ocr-recommendation-limit")).to_contain_text(
                "This PDF has 21 pages"
            )
            expect(page.locator("#ocr-recommendation-enable")).to_be_disabled()
            expect(page.locator("#ocr")).to_be_disabled()
            expect(page.locator("#submit")).to_be_enabled()
            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible(timeout=5000)
            expect(page.locator("#ocr")).to_be_disabled()
        finally:
            browser.close()


@pytest.mark.parametrize(("tool", "_operation"), OCR_RECOMMENDATION_TOOLS)
@pytest.mark.parametrize(
    "has_selectable_text",
    [True, None],
    ids=["selectable-text", "detection-unavailable"],
)
def test_page_limit_is_explained_when_pdf_has_selectable_text(
    serve_app, settings, pdf_bytes, tool, _operation, has_selectable_text
):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()

        try:
            page.route(
                "**/api/pdf/pages",
                lambda route: route.fulfill(
                    status=200,
                    json={
                        "page_count": 21,
                        "has_selectable_text": has_selectable_text,
                    },
                ),
            )
            page.goto(f"{base_url}/tools/{tool}", wait_until="networkidle")
            page.locator("#file").set_input_files(
                [
                    {
                        "name": "long-text.pdf",
                        "mimeType": "application/pdf",
                        "buffer": pdf_bytes,
                    }
                ]
            )

            expect(page.locator(".ocr-recommendation")).to_be_hidden()
            expect(page.locator("#ocr")).to_be_disabled()
            expect(page.locator("#message")).to_contain_text(
                "OCR supports PDFs with up to 20 pages"
            )
        finally:
            browser.close()


@pytest.mark.parametrize(("tool", "operation"), OCR_RECOMMENDATION_TOOLS)
@pytest.mark.parametrize(
    ("failure_code", "expected_message"),
    [
        ("ocr_no_text", "OCR found no text"),
        ("ocr_failed", "Could not recognize text"),
    ],
)
def test_ocr_failures_explain_language_and_image_quality(
    serve_app, settings, pdf_bytes, tool, operation, failure_code, expected_message
):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()

        def inspect_pdf(route):
            route.fulfill(
                status=200,
                json={"page_count": 2, "has_selectable_text": False},
            )

        def jobs(route):
            if route.request.method == "POST":
                assert operation in (route.request.post_data or "")
                route.fulfill(
                    status=202,
                    json={"job_id": "job", "status_url": "/api/jobs/job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={
                        "state": "failed",
                        "error": {"code": failure_code},
                    },
                )

        try:
            page.route("**/api/pdf/pages", inspect_pdf)
            page.route("**/api/jobs**", jobs)
            page.goto(f"{base_url}/tools/{tool}", wait_until="networkidle")
            page.locator("#file").set_input_files(
                [{"name": "scanned.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )
            page.locator("#ocr-recommendation-enable").click()
            page.locator("#submit").click()

            expect(page.locator("#message")).to_contain_text(expected_message, timeout=5000)
        finally:
            browser.close()


def test_late_scan_inspection_after_submit_does_not_show_recommendation(
    serve_app, settings, pdf_bytes
):
    with serve_app(settings) as base_url, sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        page = browser.new_page()

        page.add_init_script(
            """
            const nativeFetch = window.fetch.bind(window);
            window.__resolvePdfInspections = [];
            window.fetch = (input, init) => {
              if (String(input) === '/api/pdf/pages') {
                return new Promise(resolve => {
                  window.__resolvePdfInspections.push(payload => resolve(new Response(
                    JSON.stringify(payload),
                    { status: 200, headers: { 'Content-Type': 'application/json' } },
                  )));
                });
              }
              return nativeFetch(input, init);
            };
            """
        )

        def jobs(route):
            if route.request.method == "POST":
                route.fulfill(
                    status=202,
                    json={"job_id": "job", "status_url": "/api/jobs/job"},
                )
            else:
                route.fulfill(
                    status=200,
                    json={"state": "succeeded", "download_url": "/api/jobs/job/download"},
                )

        try:
            page.route("**/api/jobs**", jobs)
            page.goto(f"{base_url}/tools/pdf-to-word", wait_until="networkidle")
            page.locator("#file").set_input_files(
                [{"name": "scanned.pdf", "mimeType": "application/pdf", "buffer": pdf_bytes}]
            )
            page.wait_for_function("window.__resolvePdfInspections.length === 1")
            expect(page.locator("#submit")).to_be_enabled()

            page.locator("#submit").click()
            expect(page.locator("#download")).to_be_visible(timeout=5000)
            page.evaluate(
                "window.__resolvePdfInspections[0]({page_count: 2, has_selectable_text: false})"
            )
            page.wait_for_timeout(100)
            expect(page.locator(".ocr-recommendation")).to_be_hidden()
        finally:
            browser.close()
