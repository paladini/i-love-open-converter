from __future__ import annotations

# Lazy feature symbols and shared HTTP helpers are also exported to the route modules.
# ruff: noqa: F401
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
            if Path(filename or "").suffix.lower() in self.raw_extensions:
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


def __getattr__(name: str) -> object:
    return lazy_feature_attribute(name, package=__package__ or "i_love_open_converter")
