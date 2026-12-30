from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse

from .. import http_runtime as runtime
from ..capabilities import CapabilityManifest
from ..config import Settings
from ..http_runtime import BASE_DIR, IMAGE_COMING_SOON, TEMPLATES


def register_pages(
    app: FastAPI,
    settings: Settings,
    manifest: CapabilityManifest,
    enabled_operations: frozenset[str],
) -> None:
    @app.get("/", include_in_schema=False)
    async def index(request: Request):
        pdfa_is_available = "pdf.pdfa" in enabled_operations and runtime.pdfa_available()
        coming_soon = [
            (
                item["name"]["pt-BR"],
                item["name"]["en"],
                item["category"],
                item["order"],
            )
            for item in manifest.catalog_placeholders
            if item["product"] == "pdf"
            and (
                item.get("related_operation") is None
                or item["related_operation"] in enabled_operations
            )
            and (item["order"] != 20 or not pdfa_is_available)
        ]
        if not any(
            operation.product == "pdf" and operation.status == "implemented"
            for operation in manifest.operations.values()
        ):
            coming_soon = []
        return TEMPLATES.TemplateResponse(
            request,
            "index.html",
            {
                "request": request,
                "allow_url_capture": settings.allow_url_capture,
                "max_file_size_mb": settings.max_file_size_mb,
                "pdf_coming_soon": coming_soon,
                "pdfa_available": pdfa_is_available,
                "image_coming_soon": IMAGE_COMING_SOON,
                "enabled_operations": sorted(enabled_operations),
                "enabled_routes": manifest.route_paths,
                "has_starters": bool(
                    enabled_operations
                    & {"pdf.merge", "pdf.compress", "pdf.to_word", "image.compress"}
                ),
            },
        )

    @app.get("/tools/pdf-watermark", include_in_schema=False)
    async def pdf_watermark(request: Request):
        return TEMPLATES.TemplateResponse(
            request,
            "pdf-tool.html",
            {
                "request": request,
                "tool": "watermark",
                "max_file_size_mb": settings.max_file_size_mb,
            },
        )

    @app.get("/tools/pdf-page-numbers", include_in_schema=False)
    async def pdf_page_numbers(request: Request):
        return TEMPLATES.TemplateResponse(
            request,
            "pdf-tool.html",
            {
                "request": request,
                "tool": "page-numbers",
                "max_file_size_mb": settings.max_file_size_mb,
            },
        )

    @app.get("/tools/pdf-organize", include_in_schema=False)
    async def pdf_organize(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-organize.html", {"request": request})

    @app.get("/tools/pdf-crop", include_in_schema=False)
    async def pdf_crop(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-crop.html", {"request": request})

    @app.get("/tools/pdf-edit", include_in_schema=False)
    async def pdf_edit(request: Request):
        return TEMPLATES.TemplateResponse(
            request, "pdf-edit.html", {"request": request, "sign": False}
        )

    @app.get("/tools/pdf-sign", include_in_schema=False)
    async def pdf_sign(request: Request):
        return TEMPLATES.TemplateResponse(
            request, "pdf-edit.html", {"request": request, "sign": True}
        )

    @app.get("/tools/pdf-sign-certificate", include_in_schema=False)
    async def pdf_sign_certificate(request: Request):
        return TEMPLATES.TemplateResponse(
            request, "pdf-signature.html", {"request": request, "mode": "sign"}
        )

    @app.get("/tools/pdf-verify-signature", include_in_schema=False)
    async def pdf_verify_signature(request: Request):
        return TEMPLATES.TemplateResponse(
            request, "pdf-signature.html", {"request": request, "mode": "verify"}
        )

    @app.get("/tools/pdf-redact", include_in_schema=False)
    async def pdf_redact(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-redact.html", {"request": request})

    @app.get("/tools/pdf-forms", include_in_schema=False)
    async def pdf_forms(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-forms.html", {"request": request})

    @app.get("/tools/pdf-repair", include_in_schema=False)
    async def pdf_repair(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-repair.html", {"request": request})

    @app.get("/tools/pdf-extract-images", include_in_schema=False)
    async def pdf_extract_images(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-extract-images.html", {"request": request})

    @app.get("/tools/pdf-to-markdown", include_in_schema=False)
    async def pdf_to_markdown(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-to-markdown.html", {"request": request})

    @app.get("/tools/pdf-ocr", include_in_schema=False)
    async def pdf_ocr(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-ocr.html", {"request": request})

    @app.get("/tools/pdf-summary", include_in_schema=False)
    async def pdf_summary(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-summary.html", {"request": request})

    @app.get("/tools/pdf-translate", include_in_schema=False)
    async def pdf_translate(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-translate.html", {"request": request})

    @app.get("/tools/pdf-to-word", include_in_schema=False)
    async def pdf_to_word(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-to-word.html", {"request": request})

    @app.get("/tools/pdf-to-powerpoint", include_in_schema=False)
    async def pdf_to_powerpoint(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-to-powerpoint.html", {"request": request})

    @app.get("/tools/pdf-to-excel", include_in_schema=False)
    async def pdf_to_excel(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-to-excel.html", {"request": request})

    @app.get("/tools/html-to-pdf", include_in_schema=False)
    async def html_to_pdf(request: Request):
        return TEMPLATES.TemplateResponse(
            request,
            "html-to-pdf.html",
            {"request": request, "allow_url_capture": settings.allow_url_capture},
        )

    @app.get("/tools/html-to-image", include_in_schema=False)
    async def html_to_image(request: Request):
        return TEMPLATES.TemplateResponse(
            request,
            "html-to-image.html",
            {"request": request, "allow_url_capture": settings.allow_url_capture},
        )

    @app.get("/tools/office-to-pdf/{family}", include_in_schema=False)
    async def office_to_pdf(request: Request, family: str):
        labels = {
            "word": ("Word", ".doc,.docx"),
            "powerpoint": ("PowerPoint", ".ppt,.pptx"),
            "excel": ("Excel", ".xls,.xlsx"),
        }
        if family not in labels or f"office.{family}_to_pdf" not in enabled_operations:
            raise HTTPException(status_code=404)
        title, extensions = labels[family]
        return TEMPLATES.TemplateResponse(
            request,
            "office-to-pdf.html",
            {"request": request, "family": family, "title": title, "extensions": extensions},
        )

    @app.get("/tools/pdf-compare", include_in_schema=False)
    async def pdf_compare(request: Request):
        return TEMPLATES.TemplateResponse(request, "pdf-compare.html", {"request": request})

    @app.get("/tools/pdf-pdfa", include_in_schema=False)
    async def pdf_pdfa(request: Request):
        if not runtime.pdfa_available():
            raise HTTPException(
                status_code=503,
                detail={"error": {"code": "service_unavailable", "message": "PDF/A indisponível."}},
            )
        return TEMPLATES.TemplateResponse(request, "pdf-pdfa.html", {"request": request})

    @app.get("/tools/pdf-{action}", include_in_schema=False)
    async def pdf_password_tool(request: Request, action: str):
        if action not in {"protect", "unlock"} or f"pdf.{action}" not in enabled_operations:
            raise HTTPException(status_code=404, detail="Not found")
        return TEMPLATES.TemplateResponse(
            request, "pdf-password.html", {"request": request, "action": action}
        )

    @app.get("/third-party-notices", include_in_schema=False)
    async def third_party_notices():
        return FileResponse(
            BASE_DIR.parent.parent / "THIRD_PARTY_NOTICES.md", media_type="text/markdown"
        )

    @app.get("/tools/scan-to-pdf", include_in_schema=False)
    async def scan_to_pdf(request: Request):
        return TEMPLATES.TemplateResponse(request, "scan-to-pdf.html", {"request": request})
