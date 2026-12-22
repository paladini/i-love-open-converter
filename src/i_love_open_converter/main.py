from __future__ import annotations

import base64
import json
import logging
import math
import mimetypes
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
from contextlib import asynccontextmanager
from io import BytesIO
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, Headers, UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from .capabilities import CapabilityManifest, CapabilityManifestError, load_capability_manifest
from .config import Settings, get_settings
from .database import create_job, get_job, initialize, worker_is_available
from .feature_runtime import (
    install_feature_exception_fallbacks,
    lazy_feature_attribute,
    load_feature_symbols,
)
from .files import safe_filename
from .secret_broker import (
    CredentialBroker,
    CredentialBrokerError,
    CredentialCapacityError,
    credential_socket_path,
    remove_legacy_password_sidecars,
)

if TYPE_CHECKING:
    import pymupdf

    from .heic_ops import MAX_HEIC_INPUT_BYTES, InvalidHeicError, inspect_heic_header
    from .html_ops import MAX_HTML_BYTES
    from .image_ops import (
        EDITOR_COLORS,
        EDITOR_FILTERS,
        EDITOR_FRAMES,
        EDITOR_POSITIONS,
        EDITOR_SIZES,
        EDITOR_STICKERS,
        INPUT_FORMATS,
        MAX_BACKGROUND_REMOVAL_PIXELS,
        MAX_FACE_BLUR_PIXELS,
        MAX_PRIVACY_BLUR_PIXELS,
        MAX_UPSCALE_PIXELS,
        InvalidImageError,
        InvalidImageOptionsError,
        UnsupportedImageError,
        inspect_image,
        inspect_image_dimensions,
        validate_image_blur_regions,
        validate_image_crop_options,
    )
    from .ocr_ops import MAX_OCR_PAGES
    from .pdf_archive import pdfa_available
    from .pdf_ops import (
        MAX_SPLIT_PAGE_OUTPUTS,
        InvalidPdfError,
        PdfPasswordError,
        PdfPasswordInvalidError,
        _open_pdf,
        inspect_pdf,
        inspect_pdf_text,
        inspect_protected_pdf,
        list_form_fields,
        validate_crop_options,
        validate_edit_options,
        validate_form_fields,
        validate_form_updates,
        validate_page_ranges,
        validate_redactions,
    )
    from .pdf_signatures import MAX_PKCS12_BYTES
    from .pdf_text_edit import (
        PdfTextEditError,
        inspect_pdf_text_page,
        validate_pdf_text_edit_options,
    )
    from .psd_ops import InvalidPsdError, inspect_psd
    from .scan_ops import (
        MAX_SCAN_PIXELS,
        MAX_SCAN_SIDE,
        SCAN_PRESETS,
        InvalidScanImageError,
        InvalidScanOptionsError,
        inspect_scan_dimensions,
        make_scan_preview,
        validate_corners_for_image,
        validate_normalized_corners,
    )
    from .svg_ops import MAX_SVG_BYTES, InvalidSvgError, inspect_svg
    from .url_snapshot import (
        MAX_URL_TOTAL_BYTES,
        UrlSnapshotError,
        UrlSnapshotTooLargeError,
        UrlSnapshotUnsupportedError,
        fetch_public_html,
    )

logger = logging.getLogger(__name__)
_URL_FETCH_SLOTS = threading.BoundedSemaphore(4)
_PDF_FORM_OCR_SLOTS = threading.BoundedSemaphore(1)
_PDF_TEXT_INSPECTION_SLOTS = threading.BoundedSemaphore(1)
_SCAN_PREVIEW_SLOTS = threading.BoundedSemaphore(2)
MAX_SCAN_PREVIEW_INPUT_BYTES = 100 * 1024 * 1024
PDF_INPUT_PASSWORD_OPERATIONS = frozenset({"pdf.merge", "pdf.split", "pdf.organize"})
MAX_PDF_INPUT_PASSWORD_BYTES = 1024
MAX_CERTIFICATE_PASSPHRASE_BYTES = 4096
BASE_DIR = Path(__file__).resolve().parent
TEMPLATES = Jinja2Templates(directory=BASE_DIR / "templates")


def _restrict_certificate_file_acl(path: Path) -> None:
    """Restrict a Windows certificate upload to its service identity and SYSTEM."""
    system_dir = Path(os.environ.get("SystemRoot") or r"C:\Windows") / "System32"
    identity = subprocess.run(
        [str(system_dir / "whoami.exe"), "/user", "/fo", "csv", "/nh"],
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    )
    sid = re.search(r"S-\d+(?:-\d+)+", identity.stdout)
    if sid is None:
        raise OSError("Could not determine the service identity SID")
    subprocess.run(
        [
            str(system_dir / "icacls.exe"),
            str(path),
            "/inheritance:r",
            "/grant:r",
            f"*{sid.group(0)}:(F)",
            "*S-1-5-18:(F)",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=5,
    )


DEFAULT_CAPABILITY_MANIFEST = load_capability_manifest()
SUPPORTED_OPERATIONS = DEFAULT_CAPABILITY_MANIFEST.implemented_operation_ids
FAMILIES = DEFAULT_CAPABILITY_MANIFEST.office_families
_DEFAULT_RAW_OPERATION = DEFAULT_CAPABILITY_MANIFEST.operation("image.from_raw")
MAX_RAW_INPUT_BYTES = (
    _DEFAULT_RAW_OPERATION.max_input_bytes
    if _DEFAULT_RAW_OPERATION and _DEFAULT_RAW_OPERATION.max_input_bytes
    else 100 * 1024 * 1024
)
PDF_COMING_SOON = [
    (
        item["name"]["pt-BR"],
        item["name"]["en"],
        item["category"],
        item["order"],
    )
    for item in DEFAULT_CAPABILITY_MANIFEST.catalog_placeholders
    if item["product"] == "pdf"
]
IMAGE_COMING_SOON: list[tuple[str, str, str, int]] = []
SIGNATURE_REPORT_OPERATIONS = frozenset(
    operation.id
    for operation in DEFAULT_CAPABILITY_MANIFEST.operations.values()
    if operation.pack == "pdf-signatures" and operation.status == "implemented"
)
install_feature_exception_fallbacks(globals())


def _run_pdf_form_suggestions(path: Path) -> list[dict[str, Any]]:
    result = subprocess.run(
        [sys.executable, "-m", "i_love_open_converter.pdf_form_suggestions", str(path)],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        timeout=90,
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError("Local PDF field detection failed")
    suggestions = json.loads(result.stdout)
    if not isinstance(suggestions, list) or len(suggestions) > 200:
        raise ValueError("Invalid local PDF field detection output")
    return suggestions


class UploadLimitExceeded(Exception):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        self.message = message
        super().__init__(message)


def _validate_pdf_input_password(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if (
        not isinstance(value, str)
        or "\0" in value
        or len(value.encode("utf-8")) > MAX_PDF_INPUT_PASSWORD_BYTES
    ):
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "invalid_options", "message": "Senha inválida."}},
        )
    return value


def _pdf_password_http_error(
    error: PdfPasswordError, filename: str | None, file_index: int
) -> HTTPException:
    name = safe_filename(filename or "document.pdf")
    if isinstance(error, PdfPasswordInvalidError):
        message = f'A senha do arquivo "{name}" não foi aceita. Confira a senha e tente novamente.'
    else:
        message = f'Informe a senha do arquivo "{name}" para continuar.'
    return HTTPException(
        status_code=422,
        detail={
            "error": {
                "code": error.code,
                "message": message,
                "filename": name,
                "file_index": file_index,
            }
        },
    )


class LimitedMultiPartParser(MultiPartParser):
    """Enforce file size limits while multipart bytes are still streaming in."""

    def __init__(
        self,
        headers: Headers,
        stream,
        *,
        max_files: int,
        max_file_bytes: int,
        max_raw_file_bytes: int,
        raw_extensions: frozenset[str],
        max_total_bytes: int,
    ) -> None:
        super().__init__(
            headers,
            stream,
            max_files=max_files,
            max_fields=max_files * 2 + 8,
            max_part_size=1024 * 1024,
        )
        self.max_file_bytes = max_file_bytes
        self.max_raw_file_bytes = max_raw_file_bytes
        self.raw_extensions = raw_extensions
        self.max_total_bytes = max_total_bytes
        self._current_file_bytes = 0
        self._total_file_bytes = 0

    def on_part_begin(self) -> None:
        super().on_part_begin()
        self._current_file_bytes = 0

    def on_part_data(self, data: bytes, start: int, end: int) -> None:
        if self._current_part.file is not None:
            chunk_size = end - start
            self._current_file_bytes += chunk_size
            self._total_file_bytes += chunk_size
            file_limit = self.max_file_bytes
            filename = self._current_part.file.filename
            if Path(filename).suffix.lower() in self.raw_extensions:
                file_limit = min(file_limit, self.max_raw_file_bytes)
            if self._current_file_bytes > file_limit:
                raise UploadLimitExceeded(
                    "file_too_large", "O arquivo excede o limite configurado."
                )
            if self._total_file_bytes > self.max_total_bytes:
                raise UploadLimitExceeded("request_too_large", "O envio excede o limite total.")
        super().on_part_data(data, start, end)


async def parse_limited_upload_form(
    request: Request,
    settings: Settings,
    *,
    max_raw_file_bytes: int = 100 * 1024 * 1024,
    raw_extensions: frozenset[str] = frozenset(),
):
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        raise HTTPException(
            status_code=400,
            detail={
                "error": {"code": "invalid_options", "message": "Envie um formulário multipart."}
            },
        )
    content_length = request.headers.get("content-length")
    if content_length:
        try:
            body_size = int(content_length)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Content-Length inválido.") from exc
        # Reject known oversized requests before the multipart parser creates temporary files.
        if body_size > settings.max_total_upload_bytes + 1024 * 1024:
            raise HTTPException(
                status_code=413,
                detail={
                    "error": {
                        "code": "request_too_large",
                        "message": "O envio excede o limite total.",
                    }
                },
            )

    async def bounded_stream():
        body_bytes = 0
        async for chunk in request.stream():
            body_bytes += len(chunk)
            if body_bytes > settings.max_total_upload_bytes + 1024 * 1024:
                raise UploadLimitExceeded("request_too_large", "O envio excede o limite total.")
            yield chunk

    parser = LimitedMultiPartParser(
        request.headers,
        bounded_stream(),
        max_files=settings.max_files_per_job,
        max_file_bytes=settings.max_file_size_bytes,
        max_raw_file_bytes=max_raw_file_bytes,
        raw_extensions=raw_extensions,
        max_total_bytes=settings.max_total_upload_bytes,
    )
    try:
        return await parser.parse()
    except UploadLimitExceeded as exc:
        raise HTTPException(
            status_code=413,
            detail={"error": {"code": exc.code, "message": exc.message}},
        ) from exc
    except MultiPartException as exc:
        if str(exc).startswith("Too many files"):
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "too_many_files",
                        "message": "A quantidade de arquivos excede o limite.",
                    }
                },
            ) from exc
        raise HTTPException(
            status_code=400,
            detail={
                "error": {"code": "invalid_options", "message": "O formulário enviado é inválido."}
            },
        ) from exc


def _parse_watermark_placement(parsed_options: dict[str, Any]) -> dict[str, float]:
    """Validate optional normalized watermark coordinates (x, y) and scale."""
    extra: dict[str, float] = {}
    has_x = parsed_options.get("x") is not None
    has_y = parsed_options.get("y") is not None
    if has_x != has_y:
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "invalid_options", "message": "Posição inválida."}},
        )
    if has_x and has_y:
        for axis in ("x", "y"):
            raw = parsed_options[axis]
            if isinstance(raw, bool):
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Posição inválida."}},
                )
            try:
                value = float(raw)
            except (TypeError, ValueError) as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Posição inválida."}},
                ) from exc
            if not math.isfinite(value) or not 0.0 <= value <= 1.0:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Posição inválida."}},
                )
            extra[axis] = value
    if parsed_options.get("scale") is not None:
        raw_scale = parsed_options["scale"]
        if isinstance(raw_scale, bool):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Escala inválida."}},
            )
        try:
            scale = float(raw_scale)
        except (TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Escala inválida."}},
            ) from exc
        if not math.isfinite(scale) or not 0.2 <= scale <= 2.5:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Escala inválida."}},
            )
        extra["scale"] = scale
    return extra


def _parse_integer_option(value: Any, minimum: int, maximum: int) -> int | None:
    if type(value) is int:
        parsed = value
    elif isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 9:
        parsed = int(value)
    else:
        return None
    return parsed if minimum <= parsed <= maximum else None


def create_app(
    settings: Settings | None = None,
    capability_manifest: CapabilityManifest | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    manifest = capability_manifest or DEFAULT_CAPABILITY_MANIFEST
    enabled_operations = manifest.implemented_operation_ids
    raw_operation = manifest.operation("image.from_raw")
    raw_extensions = frozenset(raw_operation.input_extensions) if raw_operation else frozenset()
    raw_input_limit = (
        raw_operation.max_input_bytes
        if raw_operation and raw_operation.max_input_bytes
        else settings.max_file_size_bytes
    )
    if raw_operation and raw_operation.max_input_bytes:
        raw_input_limit = min(raw_input_limit, MAX_RAW_INPUT_BYTES)
    office_families = manifest.office_families
    signature_report_operations = frozenset(
        operation.id
        for operation in manifest.operations.values()
        if operation.pack == "pdf-signatures" and operation.status == "implemented"
    )
    credential_broker = CredentialBroker(credential_socket_path(settings.data_dir))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        load_feature_symbols(manifest.module_ids, globals(), package=__package__)
        settings.prepare()
        remove_legacy_password_sidecars(settings.jobs_dir)
        initialize(settings.database_path)
        credential_broker.start()
        try:
            yield
        finally:
            credential_broker.close()

    app = FastAPI(title="I Love Open Converter", docs_url=None, redoc_url=None, lifespan=lifespan)
    app.state.settings = settings
    app.state.capability_manifest = manifest
    app.state.credential_broker = credential_broker
    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict):
            payload = detail
        else:
            payload = {"error": {"code": "request_failed", "message": str(detail)}}
        return JSONResponse(status_code=exc.status_code, content=payload, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        del exc
        return JSONResponse(
            status_code=422,
            content={
                "error": {"code": "invalid_options", "message": "Verifique os campos enviados."}
            },
        )

    @app.get("/", include_in_schema=False)
    async def index(request: Request):
        pdfa_is_available = "pdf.pdfa" in enabled_operations and pdfa_available()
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
                "max_file_size_mb": settings.max_file_size_mb,
                "pdf_coming_soon": coming_soon,
                "pdfa_available": pdfa_is_available,
                "image_coming_soon": IMAGE_COMING_SOON,
                "enabled_operations": sorted(enabled_operations),
                "capability_routes": [
                    {"path": route.path, "operations": route.operations}
                    for route in manifest.routes
                ],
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

    @app.get("/third-party-notices", include_in_schema=False)
    async def third_party_notices():
        return FileResponse(
            BASE_DIR.parent.parent / "THIRD_PARTY_NOTICES.md", media_type="text/markdown"
        )

    @app.get("/tools/scan-to-pdf", include_in_schema=False)
    async def scan_to_pdf(request: Request):
        return TEMPLATES.TemplateResponse(request, "scan-to-pdf.html", {"request": request})

    @app.post("/api/scan/preview")
    async def scan_preview_endpoint(request: Request):
        if not _SCAN_PREVIEW_SLOTS.acquire(blocking=False):
            raise HTTPException(
                status_code=429,
                detail={"error": {"code": "scan_preview_busy"}},
                headers={"Retry-After": "1"},
            )
        form = None
        try:
            form = await parse_limited_upload_form(request, settings)
            files = form.getlist("files")
            preset = form.get("preset", "color")
            raw_corners = form.get("corners")
            raw_cleanup = form.get("cleanup")
            if (
                len(files) != 1
                or not isinstance(files[0], UploadFile)
                or not isinstance(preset, str)
                or preset not in SCAN_PRESETS
                or (
                    raw_corners is not None
                    and (not isinstance(raw_corners, str) or len(raw_corners) > 1024)
                )
                or (raw_cleanup is not None and raw_cleanup not in {"true", "false"})
            ):
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_options"}})
            upload = files[0]
            max_input_bytes = min(
                MAX_SCAN_PREVIEW_INPUT_BYTES,
                settings.max_file_size_mb * 1024 * 1024,
            )
            if upload.size is None or upload.size > max_input_bytes:
                raise HTTPException(status_code=413, detail={"error": {"code": "file_too_large"}})
            await upload.seek(0)
            corners = None
            if raw_corners is not None:
                try:
                    parsed_corners = json.loads(raw_corners)
                    corners = validate_normalized_corners(parsed_corners)
                except (json.JSONDecodeError, InvalidScanOptionsError) as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_options"}}
                    ) from exc
            try:
                preview = await run_in_threadpool(
                    make_scan_preview,
                    upload.file,
                    corners=corners,
                    preset=preset,
                    cleanup=(raw_cleanup == "true") if raw_cleanup is not None else None,
                )
            except InvalidScanImageError as exc:
                raise HTTPException(
                    status_code=422, detail={"error": {"code": "invalid_scan_image"}}
                ) from exc
            except InvalidScanOptionsError as exc:
                raise HTTPException(
                    status_code=422, detail={"error": {"code": "invalid_options"}}
                ) from exc
            response_corners = json.dumps(preview.corners, separators=(",", ":"))
            return Response(
                content=preview.content,
                media_type="image/jpeg" if preset != "black_white" else "image/png",
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                    "X-Scan-Corners": response_corners,
                    "X-Scan-Confidence": preview.confidence,
                },
            )
        finally:
            try:
                if form is not None:
                    await form.close()
            finally:
                _SCAN_PREVIEW_SLOTS.release()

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
        return TEMPLATES.TemplateResponse(request, "html-to-pdf.html", {"request": request})

    @app.get("/tools/html-to-image", include_in_schema=False)
    async def html_to_image(request: Request):
        return TEMPLATES.TemplateResponse(request, "html-to-image.html", {"request": request})

    @app.get("/tools/office-to-pdf/{family}", include_in_schema=False)
    async def office_to_pdf(request: Request, family: str):
        labels = {
            "word": ("Word", ".doc,.docx"),
            "powerpoint": ("PowerPoint", ".ppt,.pptx"),
            "excel": ("Excel", ".xls,.xlsx"),
        }
        if family not in labels:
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
        if not pdfa_available():
            raise HTTPException(
                status_code=503,
                detail={"error": {"code": "service_unavailable", "message": "PDF/A indisponível."}},
            )
        return TEMPLATES.TemplateResponse(request, "pdf-pdfa.html", {"request": request})

    @app.get("/tools/pdf-{action}", include_in_schema=False)
    async def pdf_password_tool(request: Request, action: str):
        if action not in {"protect", "unlock"}:
            raise HTTPException(status_code=404, detail="Not found")
        return TEMPLATES.TemplateResponse(
            request, "pdf-password.html", {"request": request, "action": action}
        )

    @app.post("/api/pdf/pages")
    async def pdf_pages(request: Request):
        form = await parse_limited_upload_form(
            request,
            settings,
            max_raw_file_bytes=raw_input_limit,
            raw_extensions=raw_extensions,
        )
        try:
            files = form.getlist("files")
            include_text_detection = form.get("include_text_detection", "false")
            if not isinstance(include_text_detection, str) or include_text_detection not in {
                "true",
                "false",
            }:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options"}},
                )
            if len(files) != 1 or not isinstance(files[0], UploadFile):
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_file"}})
            password = _validate_pdf_input_password(form.get("password"))
            with tempfile.TemporaryDirectory(dir=settings.data_dir) as directory:
                path = Path(directory) / "input.pdf"
                with path.open("wb") as target:
                    if include_text_detection == "true":
                        await run_in_threadpool(shutil.copyfileobj, files[0].file, target)
                    else:
                        shutil.copyfileobj(files[0].file, target)
                has_selectable_text: bool | None = None
                try:
                    if include_text_detection == "true":
                        if _PDF_TEXT_INSPECTION_SLOTS.acquire(blocking=False):
                            try:
                                count, has_selectable_text = await run_in_threadpool(
                                    inspect_pdf_text, path
                                )
                            except InvalidPdfError:
                                count = await run_in_threadpool(inspect_pdf, path, password)
                            finally:
                                _PDF_TEXT_INSPECTION_SLOTS.release()
                        else:
                            count = await run_in_threadpool(inspect_pdf, path, password)
                    else:
                        count = await run_in_threadpool(inspect_pdf, path, password)
                except PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, files[0].filename, 0) from None
                except InvalidPdfError as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
            response: dict[str, int | bool | None] = {"page_count": count}
            if include_text_detection == "true":
                response["has_selectable_text"] = has_selectable_text
            return JSONResponse(response, headers={"Cache-Control": "no-store"})
        finally:
            await form.close()

    @app.post("/api/pdf/preview")
    async def pdf_preview(request: Request):
        form = await parse_limited_upload_form(request, settings)
        try:
            files = form.getlist("files")
            page_value = form.get("page", "1")
            if (
                len(files) != 1
                or not isinstance(files[0], UploadFile)
                or not isinstance(page_value, str)
                or not page_value.isascii()
                or not page_value.isdecimal()
                or len(page_value) > 9
                or int(page_value) < 1
            ):
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_options"}})
            password = _validate_pdf_input_password(form.get("password"))
            with tempfile.TemporaryDirectory(dir=settings.data_dir) as directory:
                path = Path(directory) / "input.pdf"
                with path.open("wb") as target:
                    shutil.copyfileobj(files[0].file, target)
                try:
                    count = inspect_pdf(path, password)
                    page_number = int(page_value)
                    if page_number > count:
                        raise HTTPException(
                            status_code=422, detail={"error": {"code": "invalid_options"}}
                        )
                    with _open_pdf(path, password) as document:
                        page = document[page_number - 1]
                        scale = min(1.0, 1000 / max(page.rect.width, page.rect.height))
                        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                        image = BytesIO(pixmap.tobytes("png"))
                except PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, files[0].filename, 0) from None
                except InvalidPdfError as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
                except (RuntimeError, ValueError, ZeroDivisionError) as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
            return Response(
                content=image.getvalue(),
                media_type="image/png",
                headers={"Cache-Control": "no-store"},
            )
        finally:
            await form.close()

    @app.post("/api/pdf/text-runs")
    async def pdf_text_runs(request: Request):
        form = await parse_limited_upload_form(request, settings)
        try:
            files = form.getlist("files")
            page_value = form.get("page", "1")
            if (
                len(files) != 1
                or not isinstance(files[0], UploadFile)
                or not isinstance(page_value, str)
                or not page_value.isascii()
                or not page_value.isdecimal()
                or len(page_value) > 9
                or int(page_value) < 1
            ):
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_options"}})
            with tempfile.TemporaryDirectory(dir=settings.data_dir) as directory:
                path = Path(directory) / "input.pdf"
                with path.open("wb") as target:
                    await run_in_threadpool(shutil.copyfileobj, files[0].file, target)
                try:

                    def inspect_page() -> dict[str, Any]:
                        with _open_pdf(path) as document:
                            page_number = int(page_value)
                            if page_number > document.page_count:
                                raise HTTPException(
                                    status_code=422,
                                    detail={"error": {"code": "invalid_options"}},
                                )
                            result = inspect_pdf_text_page(document, page_number)
                            page = document[page_number - 1]
                            scale = min(1.0, 1000 / max(page.rect.width, page.rect.height))
                            pixmap = page.get_pixmap(
                                matrix=pymupdf.Matrix(scale, scale), alpha=False
                            )
                            result.update(
                                {
                                    "page": page_number,
                                    "page_count": document.page_count,
                                    "page_size": [page.rect.width, page.rect.height],
                                    "preview": base64.b64encode(pixmap.tobytes("png")).decode(
                                        "ascii"
                                    ),
                                }
                            )
                            return result

                    result = await run_in_threadpool(inspect_page)
                except PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, files[0].filename, 0) from None
                except (InvalidPdfError, RuntimeError, ValueError, ZeroDivisionError) as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        finally:
            await form.close()

    @app.post("/api/pdf/thumbnails")
    async def pdf_thumbnails(request: Request) -> dict[str, Any]:
        form = await parse_limited_upload_form(request, settings)
        try:
            files = form.getlist("files")
            start_value = form.get("start", "1")
            count_value = form.get("count", "12")
            if (
                len(files) != 1
                or not isinstance(files[0], UploadFile)
                or not isinstance(start_value, str)
                or not isinstance(count_value, str)
                or not start_value.isascii()
                or not start_value.isdecimal()
                or not count_value.isascii()
                or not count_value.isdecimal()
                or len(start_value) > 9
                or len(count_value) > 4
                or int(start_value) < 1
                or not 1 <= int(count_value) <= 24
            ):
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_options"}})
            password = _validate_pdf_input_password(form.get("password"))
            start = int(start_value)
            window = int(count_value)
            with tempfile.TemporaryDirectory(dir=settings.data_dir) as directory:
                path = Path(directory) / "input.pdf"
                with path.open("wb") as target:
                    shutil.copyfileobj(files[0].file, target)
                try:
                    total = inspect_pdf(path, password)
                    if start > total:
                        raise HTTPException(
                            status_code=422, detail={"error": {"code": "invalid_options"}}
                        )
                    end = min(total, start + window - 1)
                    thumbnails = []
                    with _open_pdf(path, password) as document:
                        for page_number in range(start, end + 1):
                            page = document[page_number - 1]
                            scale = min(1.0, 200 / max(page.rect.width, page.rect.height))
                            pixmap = page.get_pixmap(
                                matrix=pymupdf.Matrix(scale, scale), alpha=False
                            )
                            encoded = base64.b64encode(
                                pixmap.tobytes("jpeg", jpg_quality=72)
                            ).decode("ascii")
                            thumbnails.append(
                                {"page": page_number, "src": f"data:image/jpeg;base64,{encoded}"}
                            )
                except PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, files[0].filename, 0) from None
                except InvalidPdfError as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
                except (RuntimeError, ValueError, ZeroDivisionError) as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
            return JSONResponse(
                {"page_count": total, "start": start, "thumbnails": thumbnails},
                headers={"Cache-Control": "no-store"},
            )
        finally:
            await form.close()

    @app.post("/api/pdf/fields")
    async def pdf_fields(request: Request):
        form = await parse_limited_upload_form(request, settings)
        try:
            files = form.getlist("files")
            if len(files) != 1 or not isinstance(files[0], UploadFile):
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_file"}})
            page_number = form.get("page", "1")
            if not isinstance(page_number, str) or not page_number.isdigit():
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_options"}})
            with tempfile.TemporaryDirectory(dir=settings.data_dir) as directory:
                path = Path(directory) / "input.pdf"
                with path.open("wb") as target:
                    shutil.copyfileobj(files[0].file, target)
                try:
                    inspect_pdf(path)
                    with pymupdf.open(path) as document:
                        if not 1 <= int(page_number) <= document.page_count:
                            raise InvalidPdfError
                        fields = list_form_fields(document)
                        page = document[int(page_number) - 1]
                        scale = min(1.5, 1000 / max(page.rect.width, page.rect.height))
                        pixmap = page.get_pixmap(matrix=pymupdf.Matrix(scale, scale), alpha=False)
                        preview = base64.b64encode(pixmap.tobytes("png")).decode("ascii")
                        page_count = document.page_count
                        page_size = [page.rect.width, page.rect.height]
                except (InvalidPdfError, RuntimeError, ValueError) as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
            return {
                "fields": fields,
                "page_count": page_count,
                "page": int(page_number),
                "page_size": page_size,
                "preview": preview,
            }
        finally:
            await form.close()

    @app.post("/api/pdf/form-fields/suggest")
    async def suggest_pdf_fields(request: Request):
        form = await parse_limited_upload_form(request, settings)
        try:
            files = form.getlist("files")
            if len(files) != 1 or not isinstance(files[0], UploadFile):
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_file"}})
            with tempfile.TemporaryDirectory(dir=settings.data_dir) as directory:
                path = Path(directory) / "input.pdf"
                with path.open("wb") as target:
                    shutil.copyfileobj(files[0].file, target)
                if not _PDF_FORM_OCR_SLOTS.acquire(blocking=False):
                    raise HTTPException(
                        status_code=429,
                        detail={
                            "error": {"code": "detection_busy", "message": "Try again shortly."}
                        },
                    )
                try:
                    suggestions = await run_in_threadpool(_run_pdf_form_suggestions, path)
                except subprocess.TimeoutExpired as exc:
                    raise HTTPException(
                        status_code=504,
                        detail={
                            "error": {
                                "code": "detection_timeout",
                                "message": "Local detection timed out.",
                            }
                        },
                    ) from exc
                except Exception as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
                finally:
                    _PDF_FORM_OCR_SLOTS.release()
            return {"suggestions": suggestions}
        finally:
            await form.close()

    @app.get("/healthz")
    async def health() -> dict[str, str]:
        try:
            with settings.database_path.open("ab"):
                pass
        except OSError as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "error": {"code": "service_unavailable", "message": "Serviço indisponível."}
                },
            ) from exc
        return {"status": "ok"}

    @app.get("/api/worker-status")
    async def worker_status(response: Response) -> dict[str, bool]:
        response.headers["Cache-Control"] = "no-store"
        return {"available": worker_is_available(settings.database_path)}

    @app.post("/api/jobs", status_code=202)
    async def submit_job(request: Request) -> dict[str, str]:
        form = await parse_limited_upload_form(
            request,
            settings,
            max_raw_file_bytes=raw_input_limit,
            raw_extensions=raw_extensions,
        )
        try:
            return await process_upload_form(request, form)
        finally:
            await form.close()

    async def process_upload_form(request: Request, form: FormData) -> dict[str, str]:
        operation = form.get("operation")
        options = form.get("options", "{}")
        raw_files = form.getlist("files")
        raw_urls = form.getlist("url")
        url_input = raw_urls[0] if len(raw_urls) == 1 else None
        url_mode = bool(raw_urls)
        raw_watermark_files = form.getlist("watermark_image")
        files = [item for item in raw_files if isinstance(item, UploadFile)]
        watermark_upload = (
            raw_watermark_files[0]
            if len(raw_watermark_files) == 1 and isinstance(raw_watermark_files[0], UploadFile)
            else None
        )
        if (
            not isinstance(operation, str)
            or not isinstance(options, str)
            or len(files) != len(raw_files)
            or len(raw_urls) > 1
            or (url_mode and (operation not in {"html.to_pdf", "html.to_image"} or raw_files))
            or len(raw_watermark_files) > 1
            or (raw_watermark_files and watermark_upload is None)
        ):
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "invalid_options",
                        "message": "O formulário enviado é inválido.",
                    }
                },
            )
        if operation not in enabled_operations:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {"code": "unsupported_operation", "message": "Operação indisponível."}
                },
            )
        if len(files) > settings.max_files_per_job:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "too_many_files",
                        "message": "A quantidade de arquivos excede o limite.",
                    }
                },
            )
        if not files and not url_mode:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Selecione um arquivo."}},
            )
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                body_size = int(content_length)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="Content-Length inválido.") from exc
            # Allow a small multipart envelope beyond the actual configured file limit.
            if body_size > settings.max_total_upload_bytes + 1024 * 1024:
                raise HTTPException(
                    status_code=413,
                    detail={
                        "error": {
                            "code": "request_too_large",
                            "message": "O envio excede o limite total.",
                        }
                    },
                )

        try:
            parsed_options: Any = json.loads(options)
        except ValueError as exc:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {"code": "invalid_options", "message": "As opções não são válidas."}
                },
            ) from exc
        if not isinstance(parsed_options, dict):
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {"code": "invalid_options", "message": "As opções não são válidas."}
                },
            )
        validated_options: dict[str, Any] = {}
        if operation in SIGNATURE_REPORT_OPERATIONS:
            language = parsed_options.get("language", "pt-BR")
            expected_extensions = {".pdf"} if operation == "pdf.verify_signature" else None
            if (
                set(parsed_options) - {"language"}
                or language not in {"pt-BR", "en"}
                or (
                    expected_extensions is not None
                    and (
                        len(files) != 1
                        or Path(safe_filename(files[0].filename or "document.pdf")).suffix.lower()
                        not in expected_extensions
                    )
                )
                or (
                    operation == "pdf.sign_certificate"
                    and (
                        len(files) != 2
                        or Path(safe_filename(files[0].filename or "document.pdf")).suffix.lower()
                        != ".pdf"
                        or Path(
                            safe_filename(files[1].filename or "certificate.p12")
                        ).suffix.lower()
                        not in {".p12", ".pfx"}
                    )
                )
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": (
                                "Selecione os arquivos necessários e escolha um idioma válido."
                            ),
                        }
                    },
                )
            validated_options["language"] = language
        if operation == "image.to_pdf":
            rotations = parsed_options.get("rotations", [0] * len(files))
            page_size = parsed_options.get("page_size", "a4")
            orientation = parsed_options.get("orientation", "auto")
            margin = parsed_options.get("margin", "standard")
            if (
                set(parsed_options)
                - {"rotations", "page_size", "orientation", "margin", "scan_pages"}
                or not isinstance(rotations, list)
                or len(rotations) != len(files)
                or any(
                    type(value) is not int or value not in {0, 90, 180, 270} for value in rotations
                )
                or type(page_size) is not str
                or page_size not in {"a4", "letter", "image"}
                or type(orientation) is not str
                or orientation not in {"auto", "portrait", "landscape"}
                or type(margin) is not str
                or margin not in {"standard", "none"}
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Opções de página ou rotações inválidas.",
                        }
                    },
                )
            validated_options["rotations"] = rotations
            validated_options["page_size"] = page_size
            validated_options["orientation"] = orientation
            validated_options["margin"] = margin
            if "scan_pages" in parsed_options:
                scan_pages = parsed_options["scan_pages"]
                if not isinstance(scan_pages, list) or len(scan_pages) != len(files):
                    raise HTTPException(
                        status_code=422,
                        detail={"error": {"code": "invalid_options"}},
                    )
                validated_scan_pages = []
                for page_options in scan_pages:
                    if (
                        not isinstance(page_options, dict)
                        or set(page_options) != {"cleanup", "preset", "corners"}
                        or type(page_options["cleanup"]) is not bool
                        or not isinstance(page_options["preset"], str)
                        or page_options["preset"] not in SCAN_PRESETS
                    ):
                        raise HTTPException(
                            status_code=422,
                            detail={"error": {"code": "invalid_options"}},
                        )
                    raw_page_corners = page_options["corners"]
                    if raw_page_corners is None:
                        normalized_corners = None
                    else:
                        try:
                            normalized_corners = validate_normalized_corners(raw_page_corners)
                        except InvalidScanOptionsError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={"error": {"code": "invalid_options"}},
                            ) from exc
                    if page_options["cleanup"] and normalized_corners is None:
                        raise HTTPException(
                            status_code=422,
                            detail={"error": {"code": "invalid_options"}},
                        )
                    validated_scan_pages.append(
                        {
                            "cleanup": page_options["cleanup"],
                            "preset": page_options["preset"],
                            "corners": (
                                [[x, y] for x, y in normalized_corners]
                                if normalized_corners is not None
                                else None
                            ),
                        }
                    )
                validated_options["scan_pages"] = validated_scan_pages
        image_watermark_kind: str | None = None
        if operation == "image.watermark":
            image_watermark_kind = parsed_options.get("kind")
            if image_watermark_kind not in {"text", "image"}:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {"code": "invalid_options", "message": "Escolha texto ou imagem."}
                    },
                )
            if image_watermark_kind == "image":
                if (
                    watermark_upload is None
                    or not 1 <= len(files) <= settings.max_files_per_job - 1
                ):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {
                                "code": "invalid_options",
                                "message": "Selecione imagens e uma marca d'água.",
                            }
                        },
                    )
                overlay_extension = Path(
                    safe_filename(watermark_upload.filename or "overlay")
                ).suffix.lower()
                if overlay_extension not in {".png", ".jpg", ".jpeg", ".webp"}:
                    raise HTTPException(
                        status_code=415,
                        detail={
                            "error": {
                                "code": "unsupported_format",
                                "message": "Use uma marca d'água PNG, JPG ou WebP.",
                            }
                        },
                    )
                files.append(watermark_upload)
                validated_options["source_count"] = len(files) - 1
            elif watermark_upload is not None:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "O modo texto não aceita uma imagem de marca d'água.",
                        }
                    },
                )
            elif not 1 <= len(files) <= settings.max_files_per_job:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Selecione de 1 a 10 imagens.",
                        }
                    },
                )
            valid_positions = {
                "top_left",
                "top_center",
                "top_right",
                "center_left",
                "center",
                "center_right",
                "bottom_left",
                "bottom_center",
                "bottom_right",
            }
            position = parsed_options.get("position", "center")
            if position not in valid_positions:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Posição inválida."}},
                )
            opacity = parsed_options.get("opacity", 30)
            if (
                isinstance(opacity, bool)
                or not str(opacity).isdigit()
                or not 10 <= int(opacity) <= 100
            ):
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Opacidade inválida."}},
                )
            validated_options.update(
                kind=image_watermark_kind,
                position=position,
                opacity=int(opacity),
                **_parse_watermark_placement(parsed_options),
            )
            if image_watermark_kind == "text":
                text = parsed_options.get("text")
                if not isinstance(text, str) or not text.strip() or len(text) > 120:
                    raise HTTPException(
                        status_code=422,
                        detail={"error": {"code": "invalid_options", "message": "Texto inválido."}},
                    )
                validated_options["text"] = text.strip()
        image_operations = {
            "image.convert",
            "image.resize",
            "image.compress",
            "image.rotate",
            "image.meme",
            "image.upscale",
            "image.remove_background",
            "image.blur_faces",
            "image.blur_plates",
            "image.blur_regions",
            "image.editor",
            "image.from_jpg",
            "image.from_heic",
            "image.from_raw",
            "image.from_psd",
            "image.from_svg",
            "image.crop",
            "image.watermark",
        }
        if operation in {"image.editor", "image.from_psd", "image.from_svg"} and len(files) != 1:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Selecione uma imagem."}},
            )
        if operation in {"image.blur_plates", "image.blur_regions"} and len(files) != 1:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Selecione uma imagem."}},
            )
        if operation == "pdf.merge" and not 2 <= len(files) <= settings.max_files_per_job:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {"code": "invalid_options", "message": "Selecione de 2 a 10 PDFs."}
                },
            )
        single_pdf_operations = {
            "pdf.split",
            "pdf.to_image",
            "pdf.extract_images",
            "pdf.to_markdown",
            "pdf.to_word",
            "pdf.to_powerpoint",
            "pdf.to_excel",
            "pdf.page_numbers",
            "pdf.crop",
            "pdf.protect",
            "pdf.unlock",
            "pdf.redact",
            "pdf.forms",
            "pdf.repair",
            "pdf.pdfa",
            "pdf.ocr",
            "pdf.summary",
            "pdf.translate",
            "pdf.verify_signature",
            "pdf.edit_text",
        }
        if (
            (
                operation in single_pdf_operations
                or operation in office_families
                or operation
                in {
                    "html.to_pdf",
                    "html.to_image",
                    "image.meme",
                    "image.upscale",
                    "image.remove_background",
                    "image.blur_faces",
                }
            )
            and len(files) != 1
            and not (url_mode and operation in {"html.to_pdf", "html.to_image"})
        ):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Selecione um arquivo."}},
            )
        if operation == "image.to_pdf" and len(files) > settings.max_files_per_job:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "too_many_files",
                        "message": "A quantidade de arquivos excede o limite.",
                    }
                },
            )
        if operation == "image.editor":
            filter_name = parsed_options.get("filter", "original")
            frame = parsed_options.get("frame", "none")
            text = parsed_options.get("text", "")
            text_size = parsed_options.get("text_size", "medium")
            text_position = parsed_options.get("text_position", "bottom_center")
            text_color = parsed_options.get("text_color", "white")
            text_opacity = parsed_options.get("opacity", 100)
            frame_color = parsed_options.get("frame_color", "black")
            frame_width = parsed_options.get("frame_width", 5)
            sticker = parsed_options.get("sticker", "none")
            sticker_position = parsed_options.get("sticker_position", "center")
            sticker_size = parsed_options.get("sticker_size", "medium")
            sticker_color = parsed_options.get("sticker_color", "yellow")
            if (
                any(
                    not isinstance(value, str)
                    for value in (
                        filter_name,
                        frame,
                        text_size,
                        text_position,
                        text_color,
                        frame_color,
                        sticker,
                        sticker_position,
                        sticker_size,
                        sticker_color,
                    )
                )
                or filter_name not in EDITOR_FILTERS
                or frame not in EDITOR_FRAMES
                or not isinstance(text, str)
                or len(text) > 80
                or text_size not in EDITOR_SIZES
                or text_position not in EDITOR_POSITIONS
                or text_color not in EDITOR_COLORS
                or isinstance(text_opacity, bool)
                or not str(text_opacity).isdigit()
                or not 10 <= int(text_opacity) <= 100
                or frame_color not in EDITOR_COLORS
                or sticker not in EDITOR_STICKERS
                or sticker_position not in EDITOR_POSITIONS
                or sticker_size not in EDITOR_SIZES
                or sticker_color not in EDITOR_COLORS
                or isinstance(frame_width, bool)
                or not str(frame_width).isdigit()
                or not 2 <= int(frame_width) <= 12
                or (
                    not text.strip()
                    and filter_name == "original"
                    and frame == "none"
                    and sticker == "none"
                )
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Opções de edição inválidas.",
                        }
                    },
                )
            validated_options.update(
                filter=filter_name,
                frame=frame,
                frame_color=frame_color,
                frame_width=int(frame_width),
                text=text.strip(),
                text_size=text_size,
                text_position=text_position,
                text_color=text_color,
                opacity=int(text_opacity),
                sticker=sticker,
                sticker_position=sticker_position,
                sticker_size=sticker_size,
                sticker_color=sticker_color,
            )
        if operation == "pdf.pdfa" and not pdfa_available():
            raise HTTPException(
                status_code=503,
                detail={"error": {"code": "service_unavailable", "message": "PDF/A indisponível."}},
            )
        if operation == "pdf.compress":
            profile = parsed_options.get("profile", "lossless")
            if (
                set(parsed_options) - {"profile"}
                or not isinstance(profile, str)
                or profile
                not in {
                    "lossless",
                    "recommended",
                    "extreme",
                }
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Opções de compressão inválidas.",
                        }
                    },
                )
            validated_options["profile"] = profile
        if operation == "pdf.compare":
            language = parsed_options.get("language", "pt-BR")
            if len(files) != 2 or language not in ("pt-BR", "en"):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {"code": "invalid_options", "message": "Selecione dois PDFs."}
                    },
                )
            validated_options["language"] = language
        if operation == "pdf.ocr":
            language = parsed_options.get("language", "por+eng")
            if language not in {"por", "eng", "por+eng"}:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Idioma de OCR inválido.",
                        }
                    },
                )
            validated_options["language"] = language
        if operation in {
            "pdf.to_word",
            "pdf.to_excel",
            "pdf.to_markdown",
            "pdf.summary",
            "pdf.translate",
        }:
            use_ocr = parsed_options.get("ocr", False)
            language = parsed_options.get("language", "eng")
            allowed_options = {"ocr", "language"}
            if operation == "pdf.translate":
                allowed_options.update({"from", "to"})
            if (
                set(parsed_options) - allowed_options
                or type(use_ocr) is not bool
                or (
                    use_ocr
                    and (not isinstance(language, str) or language not in {"por", "eng", "por+eng"})
                )
                or (not use_ocr and "language" in parsed_options)
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {"code": "invalid_options", "message": "Opções de OCR inválidas."}
                    },
                )
            if use_ocr:
                validated_options.update(ocr=True, language=language)
        if operation == "pdf.summary" and set(parsed_options) - {"ocr", "language"}:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Opções inválidas."}},
            )
        if operation == "pdf.translate":
            source_language = parsed_options.get("from")
            target_language = parsed_options.get("to")
            if not {"from", "to"} <= set(parsed_options) or (
                source_language,
                target_language,
            ) not in {("pt-BR", "en"), ("en", "pt-BR")}:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Escolha uma direção de tradução.",
                        }
                    },
                )
            validated_options.update(
                source_language=source_language, target_language=target_language
            )
        if operation == "html.to_pdf" and parsed_options:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Opções inválidas."}},
            )
        if operation == "html.to_image":
            image_format = parsed_options.get("format")
            if set(parsed_options) != {"format"} or image_format not in {"jpg", "svg"}:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Escolha JPG ou SVG."}},
                )
            validated_options["format"] = image_format
        if url_mode:
            if not isinstance(url_input, str) or not url_input.strip() or len(url_input) > 4096:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "URL invÃ¡lida."}},
                )
            try:
                if not _URL_FETCH_SLOTS.acquire(blocking=False):
                    raise HTTPException(
                        status_code=429,
                        detail={
                            "error": {
                                "code": "url_fetch_busy",
                                "message": "Muitas capturas de URL estÃ£o em andamento.",
                            }
                        },
                    )
                try:
                    html_snapshot = await run_in_threadpool(fetch_public_html, url_input.strip())
                finally:
                    _URL_FETCH_SLOTS.release()
            except UrlSnapshotTooLargeError as exc:
                raise HTTPException(
                    status_code=413,
                    detail={
                        "error": {
                            "code": "request_too_large",
                            "message": "A pÃ¡gina excede os limites de captura.",
                        }
                    },
                ) from exc
            except UrlSnapshotUnsupportedError as exc:
                raise HTTPException(
                    status_code=415,
                    detail={
                        "error": {
                            "code": "unsupported_format",
                            "message": "A URL must return an HTML page.",
                        }
                    },
                ) from exc
            except UrlSnapshotError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_file",
                            "message": "NÃ£o foi possÃ­vel capturar a pÃ¡gina pÃºblica solicitada.",
                        }
                    },
                ) from exc
            files = [
                UploadFile(
                    file=BytesIO(html_snapshot),
                    size=len(html_snapshot),
                    filename="website.html",
                    headers=Headers({"content-type": "text/html; charset=utf-8"}),
                )
            ]
        if operation == "pdf.sign_certificate":
            secret = form.get("password", "")
        else:
            secret = form.get("password") if operation in {"pdf.protect", "pdf.unlock"} else None
        raw_pdf_passwords = form.getlist("pdf_passwords")
        if operation in PDF_INPUT_PASSWORD_OPERATIONS:
            if len(raw_pdf_passwords) > len(files):
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Senhas inválidas."}},
                )
            pdf_input_passwords = [
                _validate_pdf_input_password(value) for value in raw_pdf_passwords
            ]
            pdf_input_passwords.extend([None] * (len(files) - len(pdf_input_passwords)))
        else:
            if raw_pdf_passwords:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Senhas inválidas."}},
                )
            pdf_input_passwords = []
        if operation in {"pdf.protect", "pdf.unlock"} and (
            not isinstance(secret, str)
            or not secret
            or "\0" in secret
            or len(secret.encode("utf-8")) > 40
        ):
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "invalid_options" if operation == "pdf.protect" else "invalid_file",
                        "message": "Senha inválida.",
                    }
                },
            )
        if operation == "pdf.sign_certificate" and (
            not isinstance(secret, str)
            or "\0" in secret
            or len(secret.encode("utf-8")) > MAX_CERTIFICATE_PASSPHRASE_BYTES
        ):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Senha inválida."}},
            )
        watermark_kind: str | None = None
        if operation == "pdf.watermark":
            watermark_kind = parsed_options.get("kind")
            if watermark_kind not in {"text", "image"}:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Escolha uma marca d'água de texto ou imagem.",
                        }
                    },
                )
            expected_files = 2 if watermark_kind == "image" else 1
            if len(files) > expected_files:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "too_many_files",
                            "message": "A quantidade de arquivos excede o limite.",
                        }
                    },
                )
            if len(files) != expected_files:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Selecione o PDF e a imagem de marca d'água.",
                        }
                    },
                )
            if watermark_kind == "image":
                extensions = [
                    Path(safe_filename(item.filename or "arquivo")).suffix.lower() for item in files
                ]
                if (
                    extensions.count(".pdf") > 1
                    or sum(ext in {".png", ".jpg", ".jpeg", ".webp"} for ext in extensions) > 1
                ):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {
                                "code": "too_many_files",
                                "message": "Envie um PDF e uma imagem de marca d'água.",
                            }
                        },
                    )
                if (
                    extensions.count(".pdf") != 1
                    or sum(ext in {".png", ".jpg", ".jpeg", ".webp"} for ext in extensions) != 1
                ):
                    raise HTTPException(
                        status_code=415,
                        detail={
                            "error": {
                                "code": "unsupported_format",
                                "message": "Envie um PDF e uma imagem PNG, JPG ou WebP.",
                            }
                        },
                    )

            position = parsed_options.get("position", "center")
            valid_positions = {
                "top_left",
                "top_center",
                "top_right",
                "center_left",
                "center",
                "center_right",
                "bottom_left",
                "bottom_center",
                "bottom_right",
            }
            if position not in valid_positions:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Posição inválida."}},
                )
            raw_opacity = parsed_options.get("opacity", 0.3)
            try:
                opacity = float(raw_opacity)
            except (TypeError, ValueError) as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Opacidade inválida."}},
                ) from exc
            if isinstance(raw_opacity, bool) or not 0.1 <= opacity <= 1.0:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Opacidade inválida."}},
                )
            validated_options.update(
                kind=watermark_kind,
                position=position,
                opacity=opacity,
                **_parse_watermark_placement(parsed_options),
            )
            if watermark_kind == "text":
                text = parsed_options.get("text")
                font = parsed_options.get("font", "helv")
                font_size = parsed_options.get("font_size", 24)
                color = parsed_options.get("color", "#808080")
                if not isinstance(text, str) or not text.strip() or len(text) > 500:
                    raise HTTPException(
                        status_code=422,
                        detail={"error": {"code": "invalid_options", "message": "Texto inválido."}},
                    )
                if font not in {"helv", "tiro", "cour"}:
                    raise HTTPException(
                        status_code=422,
                        detail={"error": {"code": "invalid_options", "message": "Fonte inválida."}},
                    )
                if (
                    isinstance(font_size, bool)
                    or not str(font_size).isdigit()
                    or not 8 <= int(font_size) <= 72
                ):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {
                                "code": "invalid_options",
                                "message": "Tamanho de fonte inválido.",
                            }
                        },
                    )
                if not isinstance(color, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", color) is None:
                    raise HTTPException(
                        status_code=422,
                        detail={"error": {"code": "invalid_options", "message": "Cor inválida."}},
                    )
                validated_options.update(
                    text=text.strip(), font=font, font_size=int(font_size), color=color
                )

        if operation == "pdf.page_numbers":
            position = parsed_options.get("position", "bottom_center")
            format_name = parsed_options.get("format", "number")
            start = _parse_integer_option(parsed_options.get("start", 1), 1, 999999)
            font = parsed_options.get("font", "helv")
            font_size = _parse_integer_option(parsed_options.get("font_size", 12), 8, 48)
            color = parsed_options.get("color", "#000000")
            language = parsed_options.get("language", "pt-BR")
            if position not in {
                "top_left",
                "top_center",
                "top_right",
                "bottom_left",
                "bottom_center",
                "bottom_right",
            }:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Posição inválida."}},
                )
            if format_name not in {"number", "number_total", "page_number_total"}:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Formato inválido."}},
                )
            if start is None:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {"code": "invalid_options", "message": "Número inicial inválido."}
                    },
                )
            if font not in {"helv", "tiro", "cour"}:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Fonte inválida."}},
                )
            if font_size is None:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Tamanho de fonte inválido.",
                        }
                    },
                )
            if not isinstance(color, str) or re.fullmatch(r"#[0-9a-fA-F]{6}", color) is None:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Cor inválida."}},
                )
            if language not in {"pt-BR", "en"}:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Idioma inválido."}},
                )
            page_selection = parsed_options.get("page_selection", "all")
            facing_pages = parsed_options.get("facing_pages", False)
            if not isinstance(page_selection, str) or page_selection not in {
                "all",
                "range",
                "skip_first",
            }:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_page_selection",
                            "message": "Seleção de páginas inválida.",
                        }
                    },
                )
            if type(facing_pages) is not bool:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_page_selection",
                            "message": "A opção de páginas espelhadas é inválida.",
                        }
                    },
                )
            validated_options.update(
                position=position,
                format=format_name,
                start=start,
                font=font,
                font_size=font_size,
                color=color,
                language=language,
                page_selection=page_selection,
                facing_pages=facing_pages,
            )
            if page_selection == "range":
                range_start = _parse_integer_option(parsed_options.get("range_start"), 1, 999999)
                range_end = _parse_integer_option(parsed_options.get("range_end"), 1, 999999)
                if range_start is None or range_end is None or range_end < range_start:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {
                                "code": "invalid_page_range",
                                "message": "Informe um intervalo válido de páginas do PDF.",
                            }
                        },
                    )
                validated_options.update(range_start=range_start, range_end=range_end)
            elif page_selection == "skip_first":
                skip_first = _parse_integer_option(parsed_options.get("skip_first"), 1, 999998)
                if skip_first is None:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {
                                "code": "invalid_page_selection",
                                "message": "Informe quantas páginas iniciais deseja pular.",
                            }
                        },
                    )
                validated_options["skip_first"] = skip_first
        output_format = "PNG"
        if operation in image_operations:
            default_format = (
                "JPEG"
                if operation in {"image.meme", "image.from_heic", "image.from_raw"}
                else "PNG"
            )
            output_format = str(parsed_options.get("format", default_format)).upper()
            if operation == "image.from_jpg":
                allowed_formats = {"PNG", "GIF"}
            elif operation == "image.convert":
                allowed_formats = {"JPEG", "JPG", "PNG", "GIF", "WEBP"}
            elif operation == "image.from_heic":
                allowed_formats = {"JPEG", "JPG"}
            elif operation == "image.from_raw":
                allowed_formats = {"JPEG", "JPG"}
            else:
                allowed_formats = {"JPEG", "JPG", "PNG", "WEBP"}
            if output_format not in allowed_formats:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Formato de saída inválido.",
                        }
                    },
                )
            validated_options["format"] = "JPEG" if output_format == "JPG" else output_format
            if operation == "image.remove_background" and output_format != "PNG":
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "A remoção de fundo gera somente PNG transparente.",
                        }
                    },
                )
        if operation == "image.resize":
            raw_percent = parsed_options.get("percent")
            has_percent = raw_percent not in (None, "")
            has_dimensions = any(
                parsed_options.get(dimension) not in (None, "") for dimension in ("width", "height")
            )
            if has_percent and has_dimensions:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Informe porcentagem ou dimensões, não ambos.",
                        }
                    },
                )
            if has_percent:
                if (
                    isinstance(raw_percent, bool)
                    or not str(raw_percent).isdigit()
                    or not 1 <= int(raw_percent) <= 1000
                ):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {"code": "invalid_options", "message": "Porcentagem inválida."}
                        },
                    )
                validated_options["percent"] = int(raw_percent)
            else:
                for dimension in ("width", "height"):
                    raw = parsed_options.get(dimension)
                    if raw in (None, ""):
                        continue
                    if (
                        isinstance(raw, bool)
                        or not str(raw).isdigit()
                        or not 1 <= int(raw) <= 10000
                    ):
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {
                                    "code": "invalid_options",
                                    "message": "Dimensões inválidas.",
                                }
                            },
                        )
                    validated_options[dimension] = int(raw)
                if not any(key in validated_options for key in ("width", "height")):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {
                                "code": "invalid_options",
                                "message": "Informe largura ou altura.",
                            }
                        },
                    )
                keep_aspect = parsed_options.get("keep_aspect", True)
                if not isinstance(keep_aspect, bool):
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {"code": "invalid_options", "message": "Opções inválidas."}
                        },
                    )
                validated_options["keep_aspect"] = keep_aspect
        if operation == "image.crop":
            try:
                validated_options.update(validate_image_crop_options(parsed_options))
            except InvalidImageOptionsError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Recorte inválido."}},
                ) from exc
        if operation == "image.blur_plates" and set(parsed_options) - {"format"}:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Opções inválidas."}},
            )
        if operation == "image.blur_regions":
            if set(parsed_options) - {"format", "regions"} or "regions" not in parsed_options:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Selecione ao menos uma região para desfocar.",
                        }
                    },
                )
            validated_options["regions"] = parsed_options["regions"]
        if operation in {
            "image.from_heic",
            "image.from_raw",
            "image.from_psd",
            "image.from_svg",
        } and set(parsed_options) - {"format"}:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "OpÃ§Ãµes invÃ¡lidas."}},
            )
        if operation == "image.rotate":
            degrees = parsed_options.get("degrees")
            if isinstance(degrees, bool) or str(degrees) not in {"90", "180", "270"}:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Ângulo inválido."}},
                )
            validated_options["degrees"] = int(degrees)
        if operation == "image.upscale":
            scale = parsed_options.get("scale", 2)
            if isinstance(scale, bool) or str(scale) not in {"2", "4"}:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Escala inválida."}},
                )
            validated_options["scale"] = int(scale)
        if operation == "image.meme":
            captions = {}
            for name in ("top_text", "bottom_text"):
                value = parsed_options.get(name, "")
                if not isinstance(value, str) or len(value) > 300:
                    raise HTTPException(
                        status_code=422,
                        detail={"error": {"code": "invalid_options", "message": "Texto inválido."}},
                    )
                captions[name] = value
            if not any(value.strip() for value in captions.values()):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Informe ao menos uma legenda.",
                        }
                    },
                )
            validated_options.update(captions)
        if operation == "pdf.rotate":
            rotations = parsed_options.get("rotations")
            if rotations is not None:
                if not isinstance(rotations, dict) or not rotations or len(files) > 1:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {"code": "invalid_options", "message": "Ângulo inválido."}
                        },
                    )
                clean_rotations: dict[str, int] = {}
                for page_key, angle in rotations.items():
                    if (
                        not isinstance(page_key, str)
                        or not page_key.isdigit()
                        or int(page_key) < 1
                        or isinstance(angle, bool)
                        or str(angle) not in {"90", "180", "270"}
                    ):
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {"code": "invalid_options", "message": "Ângulo inválido."}
                            },
                        )
                    clean_rotations[str(int(page_key))] = int(angle)
                validated_options["rotations"] = clean_rotations
            else:
                degrees = parsed_options.get("degrees")
                if isinstance(degrees, bool) or str(degrees) not in {"90", "180", "270"}:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {"code": "invalid_options", "message": "Ângulo inválido."}
                        },
                    )
                validated_options["degrees"] = int(degrees)
        if operation == "pdf.split":
            ranges = parsed_options.get("ranges")
            if not isinstance(ranges, str) or not ranges.strip():
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Informe intervalos de páginas.",
                        }
                    },
                )
            validated_options["ranges"] = ranges
            if "split_mode" in parsed_options:
                split_mode = parsed_options["split_mode"]
                if not isinstance(split_mode, str) or split_mode not in {
                    "ranges",
                    "extract",
                    "pages",
                }:
                    raise HTTPException(
                        status_code=422,
                        detail={"error": {"code": "invalid_options"}},
                    )
                validated_options["split_mode"] = split_mode
        if operation == "pdf.organize":
            pages = parsed_options.get("pages")
            if (
                not isinstance(pages, list)
                or not pages
                or len(files) > 2
                or any(
                    not isinstance(item, list)
                    or len(item) != 2
                    or any(type(value) is not int or value < 1 for value in item)
                    for item in pages
                )
                or len({tuple(item) for item in pages}) != len(pages)
            ):
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Páginas inválidas."}},
                )
            validated_options["pages"] = pages
        if operation == "pdf.crop":
            validated_options = {
                "rectangle": parsed_options.get("rectangle"),
                "ranges": parsed_options.get("ranges"),
            }
        if operation == "pdf.redact":
            validated_options = {"regions": parsed_options.get("regions")}
        if operation == "pdf.forms":
            validated_options = {
                "updates": parsed_options.get("updates"),
                "create": parsed_options.get("create", []),
            }
        if operation in {"pdf.edit", "pdf.sign"}:
            validated_options = {
                key: parsed_options.get(key)
                for key in (
                    "kind",
                    "page",
                    "rectangle",
                    "color",
                    "text",
                    "font",
                    "font_size",
                    "shape",
                )
            }
            expected = 2 if validated_options["kind"] == "image" else 1
            if operation == "pdf.sign" and validated_options["kind"] != "image":
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {"code": "invalid_options", "message": "Assinatura inválida."}
                    },
                )
            if (
                len(files) != expected
                or Path(files[0].filename or "").suffix.lower() != ".pdf"
                or (
                    expected == 2
                    and Path(files[1].filename or "").suffix.lower()
                    not in {".png", ".jpg", ".jpeg", ".webp"}
                )
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Selecione os arquivos necessários.",
                        }
                    },
                )
        if operation == "pdf.edit_text":
            language = parsed_options.get("language", "pt-BR")
            if (
                len(files) != 1
                or Path(safe_filename(files[0].filename or "document.pdf")).suffix.lower() != ".pdf"
                or not isinstance(language, str)
                or language not in {"pt-BR", "en"}
                or set(parsed_options) - {"changes", "language"}
            ):
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Selecione um PDF e alterações válidas.",
                        }
                    },
                )
            try:
                changes = validate_pdf_text_edit_options(
                    {"changes": parsed_options.get("changes"), "language": language}, None
                )
            except PdfTextEditError as exc:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_options",
                            "message": "Alterações de texto inválidas.",
                        }
                    },
                ) from exc
            validated_options = {"changes": changes, "language": language}
        if operation == "image.compress" or (
            operation in image_operations
            and operation not in {"image.from_heic", "image.from_raw"}
            and output_format in {"JPEG", "JPG", "WEBP"}
        ):
            quality = parsed_options.get("quality", 85)
            if (
                isinstance(quality, bool)
                or not str(quality).isdigit()
                or not 1 <= int(quality) <= 100
            ):
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Qualidade inválida."}},
                )
            validated_options["quality"] = int(quality)

        job_id = str(uuid4())
        job_dir = settings.jobs_dir / job_id
        input_dir = job_dir / "input"
        input_dir.mkdir(parents=True, exist_ok=False)
        stored: list[dict[str, Any]] = []
        pdf_page_counts: list[int] = []
        total_size = 0
        try:
            if len(files) > settings.max_files_per_job:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "too_many_files",
                            "message": "A quantidade de arquivos excede o limite.",
                        }
                    },
                )
            for index, upload in enumerate(files):
                original_name = safe_filename(upload.filename or "imagem")
                extension = Path(original_name).suffix.lower()
                accepted_extensions = {
                    ".jpg",
                    ".jpeg",
                    ".png",
                    ".gif",
                    ".webp",
                    ".bmp",
                    ".tif",
                    ".tiff",
                }
                if operation == "image.from_jpg":
                    accepted_extensions = {".jpg", ".jpeg"}
                elif operation == "image.from_heic":
                    accepted_extensions = {".heic", ".heif", ".hif"}
                elif operation == "image.from_raw":
                    accepted_extensions = raw_extensions
                elif operation == "image.from_svg":
                    accepted_extensions = {".svg"}
                elif operation == "image.from_psd":
                    accepted_extensions = {".psd"}
                elif operation == "image.meme":
                    accepted_extensions.discard(".gif")
                is_pdf_operation = operation.startswith("pdf.")
                is_certificate_upload = operation == "pdf.sign_certificate" and index == 1
                is_html_operation = operation in {"html.to_pdf", "html.to_image"}
                if operation in office_families and extension not in office_families[operation]:
                    raise HTTPException(
                        status_code=415,
                        detail={
                            "error": {
                                "code": "unsupported_format",
                                "message": "Formato de documento não suportado.",
                            }
                        },
                    )
                is_watermark_image = (
                    (operation == "pdf.watermark" and watermark_kind == "image")
                    or (
                        operation == "image.watermark"
                        and image_watermark_kind == "image"
                        and index == len(files) - 1
                    )
                    or (
                        operation in {"pdf.edit", "pdf.sign"}
                        and validated_options["kind"] == "image"
                        and index == 1
                    )
                ) and extension in {".png", ".jpg", ".jpeg", ".webp"}
                if is_certificate_upload and extension not in {".p12", ".pfx"}:
                    raise HTTPException(
                        status_code=415,
                        detail={
                            "error": {
                                "code": "unsupported_format",
                                "message": "Envie um certificado PKCS#12 (.p12 ou .pfx).",
                            }
                        },
                    )
                if (
                    is_pdf_operation
                    and not is_certificate_upload
                    and extension != ".pdf"
                    and not is_watermark_image
                ):
                    raise HTTPException(
                        status_code=415,
                        detail={
                            "error": {
                                "code": "unsupported_format",
                                "message": "Envie um arquivo PDF.",
                            }
                        },
                    )
                if is_html_operation and extension not in {".html", ".htm"}:
                    raise HTTPException(
                        status_code=415,
                        detail={
                            "error": {
                                "code": "unsupported_format",
                                "message": "Envie um arquivo HTML (.html ou .htm).",
                            }
                        },
                    )
                if (
                    not is_pdf_operation
                    and not is_html_operation
                    and operation not in office_families
                    and extension not in accepted_extensions
                ):
                    raise HTTPException(
                        status_code=415,
                        detail={
                            "error": {
                                "code": "unsupported_format",
                                "message": "Formato de imagem não suportado.",
                            }
                        },
                    )
                destination = input_dir / f"{index}_{original_name}"
                file_size = 0
                if is_certificate_upload:
                    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                    if os.name == "nt":
                        os.close(descriptor)
                        try:
                            await run_in_threadpool(_restrict_certificate_file_acl, destination)
                        except (OSError, subprocess.SubprocessError) as exc:
                            destination.unlink(missing_ok=True)
                            raise HTTPException(
                                status_code=503,
                                detail={
                                    "error": {
                                        "code": "service_unavailable",
                                        "message": (
                                            "Não foi possível proteger o certificado temporário."
                                        ),
                                    }
                                },
                            ) from exc
                        target_context = destination.open("wb")
                    else:
                        target_context = os.fdopen(descriptor, "wb")
                else:
                    target_context = destination.open("xb")
                with target_context as target:
                    while chunk := await upload.read(64 * 1024):
                        file_size += len(chunk)
                        total_size += len(chunk)
                        html_limit = MAX_URL_TOTAL_BYTES if url_mode else MAX_HTML_BYTES
                        if is_html_operation and file_size > html_limit:
                            raise HTTPException(
                                status_code=413,
                                detail={
                                    "error": {
                                        "code": "file_too_large",
                                        "message": "O HTML capturado excede o limite.",
                                    }
                                },
                            )
                        if file_size > settings.max_file_size_bytes:
                            raise HTTPException(
                                status_code=413,
                                detail={
                                    "error": {
                                        "code": "file_too_large",
                                        "message": "O arquivo excede o limite configurado.",
                                    }
                                },
                            )
                        if is_certificate_upload and file_size > MAX_PKCS12_BYTES:
                            raise HTTPException(
                                status_code=413,
                                detail={
                                    "error": {
                                        "code": "file_too_large",
                                        "message": (
                                            "O certificado PKCS#12 excede o limite de 4 MiB."
                                        ),
                                    }
                                },
                            )
                        if operation == "image.from_heic" and file_size > MAX_HEIC_INPUT_BYTES:
                            raise HTTPException(
                                status_code=413,
                                detail={
                                    "error": {
                                        "code": "file_too_large",
                                        "message": "O HEIC/HEIF excede o limite de 100 MiB.",
                                    }
                                },
                            )
                        if operation == "image.from_raw" and file_size > raw_input_limit:
                            raise HTTPException(
                                status_code=413,
                                detail={
                                    "error": {
                                        "code": "file_too_large",
                                        "message": "O arquivo RAW excede o limite de 100 MiB.",
                                    }
                                },
                            )
                        if operation == "image.from_svg" and file_size > MAX_SVG_BYTES:
                            raise HTTPException(
                                status_code=413,
                                detail={
                                    "error": {
                                        "code": "file_too_large",
                                        "message": "O SVG excede o limite de 10 MiB.",
                                    }
                                },
                            )
                        if total_size > settings.max_total_upload_bytes:
                            raise HTTPException(
                                status_code=413,
                                detail={
                                    "error": {
                                        "code": "request_too_large",
                                        "message": "O envio excede o limite total.",
                                    }
                                },
                            )
                        target.write(chunk)
                if operation in FAMILIES:
                    content_type = "application/octet-stream"
                elif is_html_operation:
                    content_type = "text/html"
                elif is_certificate_upload:
                    content_type = "application/x-pkcs12"
                elif is_pdf_operation and not is_watermark_image:
                    try:
                        page_count = (
                            0
                            if operation == "pdf.repair"
                            else inspect_protected_pdf(destination, secret)
                            if operation == "pdf.unlock"
                            else inspect_pdf(
                                destination,
                                pdf_input_passwords[index]
                                if operation in PDF_INPUT_PASSWORD_OPERATIONS
                                else None,
                            )
                        )
                        pdf_page_counts.append(page_count)
                        content_type = "application/pdf"
                        if operation in {"pdf.summary", "pdf.translate"} and page_count > 100:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": (
                                            "translation_too_large"
                                            if operation == "pdf.translate"
                                            else "summary_too_large"
                                        ),
                                        "message": "O PDF excede os limites de tamanho "
                                        "da operação.",
                                    }
                                },
                            )
                    except PdfPasswordError as exc:
                        raise _pdf_password_http_error(exc, original_name, index) from exc
                    except InvalidPdfError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {
                                    "code": "invalid_file",
                                    "message": "O PDF é inválido ou protegido por senha.",
                                }
                            },
                        ) from exc
                    if operation == "pdf.rotate" and "rotations" in validated_options:
                        if any(int(p) > page_count for p in validated_options["rotations"]):
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "Páginas inválidas para este PDF.",
                                    }
                                },
                            )
                    if operation == "pdf.split":
                        try:
                            page_ranges = validate_page_ranges(
                                validated_options["ranges"], page_count
                            )
                        except InvalidPdfError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "Intervalos de páginas inválidos para este PDF.",
                                    }
                                },
                            ) from exc
                        if (
                            validated_options.get("split_mode") == "pages"
                            and sum(last - first + 1 for first, last in page_ranges)
                            > MAX_SPLIT_PAGE_OUTPUTS
                        ):
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "page_limit_exceeded",
                                        "message": (
                                            "A extração por página aceita até 1.000 páginas "
                                            "selecionadas por arquivo."
                                        ),
                                    }
                                },
                            )
                    if operation == "pdf.ocr" and page_count > MAX_OCR_PAGES:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {
                                    "code": "page_limit_exceeded",
                                    "message": "O PDF pode ter no máximo 20 páginas para OCR.",
                                }
                            },
                        )
                    if validated_options.get("ocr") and page_count > MAX_OCR_PAGES:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {
                                    "code": "page_limit_exceeded",
                                    "message": "OCR local aceita no máximo 20 páginas por PDF.",
                                }
                            },
                        )
                    if operation == "pdf.crop":
                        try:
                            validate_crop_options(validated_options, page_count)
                        except InvalidPdfError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "Recorte inválido.",
                                    }
                                },
                            ) from exc
                    if operation == "pdf.redact":
                        try:
                            validate_redactions(validated_options, page_count)
                        except InvalidPdfError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "Áreas inválidas.",
                                    }
                                },
                            ) from exc
                    if operation == "pdf.forms":
                        try:
                            with pymupdf.open(destination) as document:
                                validate_form_updates(document, validated_options["updates"])
                                validate_form_fields(document, validated_options["create"])
                        except InvalidPdfError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "Campos inválidos.",
                                    }
                                },
                            ) from exc
                    if operation in {"pdf.edit", "pdf.sign"}:
                        try:
                            validate_edit_options(validated_options, page_count)
                        except InvalidPdfError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "Edição inválida.",
                                    }
                                },
                            ) from exc
                    if operation == "pdf.edit_text":
                        try:
                            validated_options["changes"] = validate_pdf_text_edit_options(
                                validated_options, page_count
                            )
                        except PdfTextEditError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "Uma página selecionada não existe.",
                                    }
                                },
                            ) from exc
                elif operation == "image.from_svg":
                    try:
                        width, height = inspect_svg(destination)
                    except InvalidSvgError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {
                                    "code": "invalid_file",
                                    "message": "O SVG não é válido ou usa recursos não suportados.",
                                }
                            },
                        ) from exc
                    content_type = "image/svg+xml"
                    validated_options.update(width=width, height=height)
                elif operation == "image.from_psd":
                    try:
                        width, height = inspect_psd(destination)
                    except InvalidPsdError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {
                                    "code": "invalid_file",
                                    "message": (
                                        "O PSD não é válido ou excede os limites de modo, "
                                        "profundidade ou 40 MP."
                                    ),
                                }
                            },
                        ) from exc
                    content_type = "image/vnd.adobe.photoshop"
                    validated_options.update(width=width, height=height)
                elif operation == "image.from_heic":
                    try:
                        inspect_heic_header(destination)
                    except InvalidHeicError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {
                                    "code": "invalid_file",
                                    "message": "O arquivo não contém uma imagem HEIC/HEIF válida.",
                                }
                            },
                        ) from exc
                    content_type = "image/heic"
                elif operation == "image.from_raw":
                    content_type = "image/x-camera-raw"
                else:
                    if operation == "image.to_pdf" and "scan_pages" in validated_options:
                        try:
                            width, height = inspect_scan_dimensions(destination)
                            scan_config = validated_options["scan_pages"][index]
                            if (
                                width > MAX_SCAN_SIDE
                                or height > MAX_SCAN_SIDE
                                or width * height > MAX_SCAN_PIXELS
                            ):
                                raise InvalidScanImageError
                            if scan_config["corners"] is not None:
                                validate_corners_for_image(
                                    validate_normalized_corners(scan_config["corners"]),
                                    width,
                                    height,
                                )
                        except InvalidScanImageError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={"error": {"code": "scan_image_too_large"}},
                            ) from exc
                        except InvalidScanOptionsError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={"error": {"code": "invalid_options"}},
                            ) from exc
                    try:
                        image_format, content_type = inspect_image(destination)
                    except UnsupportedImageError as exc:
                        raise HTTPException(
                            status_code=415,
                            detail={
                                "error": {
                                    "code": "unsupported_format",
                                    "message": "Formato de imagem não suportado.",
                                }
                            },
                        ) from exc
                    except InvalidImageError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={
                                "error": {
                                    "code": "invalid_file",
                                    "message": "O arquivo não é uma imagem válida.",
                                }
                            },
                        ) from exc
                    if (
                        image_format not in INPUT_FORMATS
                        or (operation == "image.from_jpg" and image_format != "JPEG")
                        or (is_watermark_image and image_format not in {"PNG", "JPEG", "WEBP"})
                    ):
                        raise HTTPException(
                            status_code=415,
                            detail={
                                "error": {
                                    "code": "unsupported_format",
                                    "message": "Formato de imagem não suportado.",
                                }
                            },
                        )
                    if operation == "image.upscale":
                        try:
                            width, height = inspect_image_dimensions(destination)
                        except InvalidImageError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={"error": {"code": "invalid_file"}},
                            ) from exc
                        scale = validated_options["scale"]
                        if width * scale * height * scale > MAX_UPSCALE_PIXELS:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "Saída acima do limite de 40 MP.",
                                    }
                                },
                            )
                    if operation == "image.remove_background":
                        try:
                            width, height = inspect_image_dimensions(destination)
                        except InvalidImageError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={"error": {"code": "invalid_file"}},
                            ) from exc
                        if width * height > MAX_BACKGROUND_REMOVAL_PIXELS:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "A imagem excede o limite de 40 MP.",
                                    }
                                },
                            )
                    if operation == "image.blur_faces":
                        try:
                            width, height = inspect_image_dimensions(destination)
                        except InvalidImageError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={"error": {"code": "invalid_file"}},
                            ) from exc
                        if width * height > MAX_FACE_BLUR_PIXELS:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "A imagem excede o limite de 40 MP.",
                                    }
                                },
                            )
                    if operation in {"image.blur_plates", "image.blur_regions"}:
                        try:
                            width, height = inspect_image_dimensions(destination)
                        except InvalidImageError as exc:
                            raise HTTPException(
                                status_code=422,
                                detail={"error": {"code": "invalid_file"}},
                            ) from exc
                        if width * height > MAX_PRIVACY_BLUR_PIXELS:
                            raise HTTPException(
                                status_code=422,
                                detail={
                                    "error": {
                                        "code": "invalid_options",
                                        "message": "A imagem excede o limite de 40 MP.",
                                    }
                                },
                            )
                        if operation == "image.blur_regions":
                            try:
                                validate_image_blur_regions(
                                    validated_options.get("regions"), width, height
                                )
                            except InvalidImageOptionsError as exc:
                                raise HTTPException(
                                    status_code=422,
                                    detail={
                                        "error": {
                                            "code": "invalid_options",
                                            "message": "As regiões de desfoque são inválidas.",
                                        }
                                    },
                                ) from exc
                stored.append(
                    {
                        "name": original_name,
                        "relative_path": destination.relative_to(settings.data_dir).as_posix(),
                        "content_type": content_type,
                        "size_bytes": file_size,
                    }
                )
            if operation == "pdf.page_numbers":
                page_count = pdf_page_counts[0]
                exceeds_document = (
                    validated_options["page_selection"] == "range"
                    and validated_options["range_end"] > page_count
                ) or (
                    validated_options["page_selection"] == "skip_first"
                    and validated_options["skip_first"] >= page_count
                )
                if exceeds_document:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {
                                "code": "page_range_out_of_bounds",
                                "message": (
                                    f"A seleção excede o PDF, que tem {page_count} páginas. "
                                    f"Escolha páginas entre 1 e {page_count}."
                                ),
                                "page_count": page_count,
                            }
                        },
                    )
            if operation == "pdf.organize" and any(
                file_number > len(pdf_page_counts) or page > pdf_page_counts[file_number - 1]
                for file_number, page in validated_options["pages"]
            ):
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_options", "message": "Páginas inválidas."}},
                )
            if operation in PDF_INPUT_PASSWORD_OPERATIONS:
                # Keep only non-secret submission state in the job row so the
                # worker can distinguish an expired handoff from no password.
                # This server-owned value overwrites any similarly named input.
                validated_options["_pdf_input_passwords_submitted"] = any(pdf_input_passwords)
            credentials: dict[str, Any] = {}
            if secret is not None:
                credentials["password"] = secret
            if operation in PDF_INPUT_PASSWORD_OPERATIONS and any(pdf_input_passwords):
                credentials["pdf_passwords"] = [password or "" for password in pdf_input_passwords]
            if credentials:
                try:
                    credential_broker.register(job_id, credentials)
                except CredentialCapacityError as exc:
                    raise HTTPException(
                        status_code=503,
                        detail={
                            "error": {
                                "code": "service_unavailable",
                                "message": (
                                    "Muitos documentos protegidos estão na fila. "
                                    "Tente novamente em instantes."
                                ),
                            }
                        },
                    ) from exc
                except CredentialBrokerError as exc:
                    raise HTTPException(
                        status_code=503,
                        detail={
                            "error": {
                                "code": "service_unavailable",
                                "message": (
                                    "Não foi possível iniciar o processamento protegido. "
                                    "Tente novamente."
                                ),
                            }
                        },
                    ) from exc
            create_job(
                settings.database_path,
                job_id=job_id,
                operation=operation,
                options=validated_options,
                retention_hours=settings.job_retention_hours,
                artifacts=stored,
            )
        except Exception:
            credential_broker.discard(job_id)
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
        finally:
            for upload in files:
                await upload.close()

        return {"job_id": job_id, "state": "queued", "status_url": f"/api/jobs/{job_id}"}

    @app.get("/api/jobs/{job_id}")
    async def job_status(job_id: str, http_response: Response) -> dict[str, Any]:
        http_response.headers["Cache-Control"] = "no-store"
        try:
            normalized_id = str(UUID(job_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Conversão não encontrada."}},
            ) from exc
        job = get_job(settings.database_path, normalized_id)
        if job is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Conversão não encontrada."}},
            )
        response: dict[str, Any] = {"job_id": normalized_id, "state": job["state"]}
        if job["state"] == "queued":
            response["worker_available"] = worker_is_available(settings.database_path)
        if job["state"] == "failed":
            response["error"] = {"code": job["error_code"], "message": job["error_message"]}
        if job["state"] == "succeeded":
            outputs = [item for item in job["artifacts"] if item["role"] == "output"]
            inputs = [item for item in job["artifacts"] if item["role"] == "input"]
            response["download_url"] = f"/api/jobs/{normalized_id}/download"
            response["input_size_bytes"] = sum(item["size_bytes"] for item in inputs)
            response["files"] = [
                {"name": item["name"], "size_bytes": item["size_bytes"]} for item in outputs
            ]
            if job["operation"] in signature_report_operations:
                response["signature_report_url"] = f"/api/jobs/{normalized_id}/signature-report"
        return response

    @app.get("/api/jobs/{job_id}/signature-report")
    async def signature_report(job_id: str) -> FileResponse:
        try:
            normalized_id = str(UUID(job_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Relatório não encontrado."}},
            ) from exc
        job = get_job(settings.database_path, normalized_id)
        if job is None or job["operation"] not in signature_report_operations:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Relatório não encontrado."}},
            )
        if job["state"] != "succeeded":
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "job_not_ready",
                        "message": "O relatório ainda está sendo preparado.",
                    }
                },
            )
        job_dir = (settings.jobs_dir / normalized_id).resolve()
        output_dir = (job_dir / "output").resolve()
        report_path = (output_dir / "signature-report.json").resolve()
        if (
            not job_dir.is_relative_to(settings.jobs_dir.resolve())
            or not output_dir.is_relative_to(job_dir)
            or not report_path.is_relative_to(output_dir)
            or not report_path.is_file()
        ):
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Relatório não encontrado."}},
            )
        return FileResponse(
            report_path,
            filename="signature-report.json",
            media_type="application/json",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/jobs/{job_id}/preview")
    async def pdf_edit_job_preview(job_id: str, page: int = 1) -> Response:
        try:
            normalized_id = str(UUID(job_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Resultado não encontrado."}},
            ) from exc
        job = get_job(settings.database_path, normalized_id)
        if job is None or job["operation"] != "pdf.edit_text":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Resultado não encontrado."}},
            )
        if job["state"] != "succeeded":
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "job_not_ready",
                        "message": "O resultado ainda está sendo preparado.",
                    }
                },
            )
        outputs = [item for item in job["artifacts"] if item["role"] == "output"]
        if len(outputs) != 1 or Path(outputs[0]["name"]).suffix.lower() != ".pdf":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Resultado não encontrado."}},
            )
        job_dir = (settings.jobs_dir / normalized_id).resolve()
        output_dir = (job_dir / "output").resolve()
        path = (settings.data_dir / outputs[0]["relative_path"]).resolve()
        if (
            not job_dir.is_relative_to(settings.jobs_dir.resolve())
            or not output_dir.is_relative_to(job_dir)
            or not path.is_relative_to(output_dir)
            or not path.is_file()
        ):
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Resultado não encontrado."}},
            )
        try:

            def render_page() -> bytes:
                with _open_pdf(path) as document:
                    if not 1 <= page <= document.page_count:
                        raise ValueError("invalid_page")
                    selected = document[page - 1]
                    scale = min(1.0, 1000 / max(selected.rect.width, selected.rect.height))
                    return selected.get_pixmap(
                        matrix=pymupdf.Matrix(scale, scale), alpha=False
                    ).tobytes("png")

            preview = await run_in_threadpool(render_page)
        except (InvalidPdfError, RuntimeError, ValueError, ZeroDivisionError) as exc:
            raise HTTPException(
                status_code=422, detail={"error": {"code": "invalid_options"}}
            ) from exc
        return Response(
            content=preview,
            media_type="image/png",
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/jobs/{job_id}/download")
    async def download(job_id: str) -> FileResponse:
        try:
            normalized_id = str(UUID(job_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Conversão não encontrada."}},
            ) from exc
        job = get_job(settings.database_path, normalized_id)
        if job is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Conversão não encontrada."}},
            )
        if job["state"] != "succeeded":
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "job_not_ready",
                        "message": "O arquivo ainda está sendo preparado.",
                    }
                },
            )
        outputs = [item for item in job["artifacts"] if item["role"] == "output"]
        if len(outputs) != 1:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Resultado não encontrado."}},
            )
        artifact = outputs[0]
        path = (settings.data_dir / artifact["relative_path"]).resolve()
        if not path.is_relative_to(settings.data_dir.resolve()) or not path.is_file():
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Resultado não encontrado."}},
            )
        media_type = artifact["content_type"] or mimetypes.guess_type(artifact["name"])[0]
        return FileResponse(
            path,
            filename=artifact["name"],
            media_type=media_type or "application/octet-stream",
        )

    def is_manifest_route(path: str) -> bool:
        return path.startswith(("/tools/", "/api/scan/", "/api/pdf/")) or path in {
            "/api/jobs/{job_id}/signature-report",
            "/api/jobs/{job_id}/preview",
        }

    registered_manifest_paths = {
        route.path for route in app.router.routes if is_manifest_route(route.path)
    }
    declared_manifest_paths = {route.path for route in manifest.routes}
    if registered_manifest_paths != declared_manifest_paths:
        missing = registered_manifest_paths - declared_manifest_paths
        unknown = declared_manifest_paths - registered_manifest_paths
        raise CapabilityManifestError(
            "Capability route contract does not match the application routes; "
            f"missing descriptors={sorted(missing)}, unknown routes={sorted(unknown)}."
        )
    active_manifest_paths = manifest.route_paths
    app.router.routes = [
        route
        for route in app.router.routes
        if not is_manifest_route(route.path) or route.path in active_manifest_paths
    ]

    return app


app = create_app()


def __getattr__(name: str) -> object:
    return lazy_feature_attribute(name, package=__package__)
