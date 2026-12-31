from __future__ import annotations

import base64
import json
import shutil
import subprocess
import tempfile
from io import BytesIO
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from .. import http_runtime as runtime
from ..config import Settings
from ..http_runtime import (
    MAX_SCAN_PREVIEW_INPUT_BYTES,
    _pdf_password_http_error,
    _run_pdf_form_suggestions,
    _validate_pdf_input_password,
    parse_limited_upload_form,
)


def register_previews(
    app: FastAPI, settings: Settings, raw_input_limit: int, raw_extensions: frozenset[str]
) -> None:
    @app.post("/api/scan/preview")
    async def scan_preview_endpoint(request: Request):
        if not runtime._SCAN_PREVIEW_SLOTS.acquire(blocking=False):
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
                or preset not in runtime.SCAN_PRESETS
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
                    corners = runtime.validate_normalized_corners(parsed_corners)
                except (json.JSONDecodeError, runtime.InvalidScanOptionsError) as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_options"}}
                    ) from exc
            try:
                preview = await run_in_threadpool(
                    runtime.make_scan_preview,
                    upload.file,
                    corners=corners,
                    preset=preset,
                    cleanup=(raw_cleanup == "true") if raw_cleanup is not None else None,
                )
            except runtime.InvalidScanImageError as exc:
                raise HTTPException(
                    status_code=422, detail={"error": {"code": "invalid_scan_image"}}
                ) from exc
            except runtime.InvalidScanOptionsError as exc:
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
                runtime._SCAN_PREVIEW_SLOTS.release()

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
                        if runtime._PDF_TEXT_INSPECTION_SLOTS.acquire(blocking=False):
                            try:
                                count, has_selectable_text = await run_in_threadpool(
                                    runtime.inspect_pdf_text, path
                                )
                            except runtime.InvalidPdfError:
                                count = await run_in_threadpool(runtime.inspect_pdf, path, password)
                            finally:
                                runtime._PDF_TEXT_INSPECTION_SLOTS.release()
                        else:
                            count = await run_in_threadpool(runtime.inspect_pdf, path, password)
                    else:
                        count = await run_in_threadpool(runtime.inspect_pdf, path, password)
                except runtime.PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, files[0].filename, 0) from None
                except runtime.InvalidPdfError as exc:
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
                    count = runtime.inspect_pdf(path, password)
                    page_number = int(page_value)
                    if page_number > count:
                        raise HTTPException(
                            status_code=422, detail={"error": {"code": "invalid_options"}}
                        )
                    with runtime._open_pdf(path, password) as document:
                        page = document[page_number - 1]
                        scale = min(1.0, 1000 / max(page.rect.width, page.rect.height))
                        pixmap = page.get_pixmap(
                            matrix=runtime.pymupdf.Matrix(scale, scale), alpha=False
                        )
                        image = BytesIO(pixmap.tobytes("png"))
                except runtime.PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, files[0].filename, 0) from None
                except runtime.InvalidPdfError as exc:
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
                        with runtime._open_pdf(path) as document:
                            page_number = int(page_value)
                            if page_number > document.page_count:
                                raise HTTPException(
                                    status_code=422,
                                    detail={"error": {"code": "invalid_options"}},
                                )
                            result = runtime.inspect_pdf_text_page(document, page_number)
                            page = document[page_number - 1]
                            scale = min(1.0, 1000 / max(page.rect.width, page.rect.height))
                            pixmap = page.get_pixmap(
                                matrix=runtime.pymupdf.Matrix(scale, scale), alpha=False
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
                except runtime.PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, files[0].filename, 0) from None
                except (
                    runtime.InvalidPdfError,
                    RuntimeError,
                    ValueError,
                    ZeroDivisionError,
                ) as exc:
                    raise HTTPException(
                        status_code=422, detail={"error": {"code": "invalid_file"}}
                    ) from exc
            return JSONResponse(result, headers={"Cache-Control": "no-store"})
        finally:
            await form.close()

    @app.post("/api/pdf/thumbnails")
    async def pdf_thumbnails(request: Request) -> JSONResponse:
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
                    total = runtime.inspect_pdf(path, password)
                    if start > total:
                        raise HTTPException(
                            status_code=422, detail={"error": {"code": "invalid_options"}}
                        )
                    end = min(total, start + window - 1)
                    thumbnails = []
                    with runtime._open_pdf(path, password) as document:
                        for page_number in range(start, end + 1):
                            page = document[page_number - 1]
                            scale = min(1.0, 200 / max(page.rect.width, page.rect.height))
                            pixmap = page.get_pixmap(
                                matrix=runtime.pymupdf.Matrix(scale, scale), alpha=False
                            )
                            encoded = base64.b64encode(
                                pixmap.tobytes("jpeg", jpg_quality=72)
                            ).decode("ascii")
                            thumbnails.append(
                                {"page": page_number, "src": f"data:image/jpeg;base64,{encoded}"}
                            )
                except runtime.PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, files[0].filename, 0) from None
                except runtime.InvalidPdfError as exc:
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
                    runtime.inspect_pdf(path)
                    with runtime.pymupdf.open(path) as document:
                        if not 1 <= int(page_number) <= document.page_count:
                            raise runtime.InvalidPdfError
                        fields = runtime.list_form_fields(document)
                        page = document[int(page_number) - 1]
                        scale = min(1.5, 1000 / max(page.rect.width, page.rect.height))
                        pixmap = page.get_pixmap(
                            matrix=runtime.pymupdf.Matrix(scale, scale), alpha=False
                        )
                        preview = base64.b64encode(pixmap.tobytes("png")).decode("ascii")
                        page_count = document.page_count
                        page_size = [page.rect.width, page.rect.height]
                except (runtime.InvalidPdfError, RuntimeError, ValueError) as exc:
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
        if "pdf-ocr" not in request.app.state.capability_manifest.included_pack_ids:
            raise HTTPException(status_code=404, detail={"error": {"code": "ocr_unavailable"}})
        form = await parse_limited_upload_form(request, settings)
        try:
            files = form.getlist("files")
            if len(files) != 1 or not isinstance(files[0], UploadFile):
                raise HTTPException(status_code=422, detail={"error": {"code": "invalid_file"}})
            with tempfile.TemporaryDirectory(dir=settings.data_dir) as directory:
                path = Path(directory) / "input.pdf"
                with path.open("wb") as target:
                    shutil.copyfileobj(files[0].file, target)
                if not runtime._PDF_FORM_OCR_SLOTS.acquire(blocking=False):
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
                    runtime._PDF_FORM_OCR_SLOTS.release()
            return {"suggestions": suggestions}
        finally:
            await form.close()
