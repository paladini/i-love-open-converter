from __future__ import annotations

import errno
import hashlib
import mimetypes
import os
import secrets
import shutil
import sqlite3
from collections.abc import AsyncGenerator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import UUID

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.types import Receive, Scope, Send

from .. import http_runtime as runtime
from ..config import Settings
from ..database import delete_expired_jobs, get_visible_job, revoke_result, worker_is_available
from ..http_runtime import parse_limited_upload_form
from ..secret_broker import CredentialBroker
from . import uploads


class ResultFileResponse(FileResponse):
    """Pin the file before sending headers, including for byte-range requests."""

    _reader: anyio.AsyncFile[bytes]

    @asynccontextmanager
    async def _open_file(self) -> AsyncGenerator[anyio.AsyncFile[bytes]]:
        yield self._reader

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            reader = await anyio.open_file(self.path, "rb")
        except FileNotFoundError:
            await Response(status_code=404)(scope, receive, send)
            return
        try:
            self._reader = reader
            self.stat_result = os.fstat(reader.wrapped.fileno())
            self.set_stat_headers(self.stat_result)
            extensions = dict(scope.get("extensions", {}))
            extensions.pop("http.response.pathsend", None)
            await super().__call__({**scope, "extensions": extensions}, receive, send)
        finally:
            with anyio.CancelScope(shield=True):
                await reader.aclose()


def _remove_revoked_result(settings: Settings, job_id: str) -> bool:
    try:
        shutil.rmtree(settings.jobs_dir / job_id)
    except FileNotFoundError:
        pass
    except OSError:
        # A reader can still hold the file on Windows. The worker will retry.
        return False
    delete_expired_jobs(settings.database_path, [job_id])
    return True


def register_jobs(
    app: FastAPI,
    settings: Settings,
    raw_input_limit: int,
    raw_extensions: frozenset[str],
    enabled_operations: frozenset[str],
    office_families: Mapping[str, frozenset[str]],
    signature_report_operations: frozenset[str],
    credential_broker: CredentialBroker,
) -> None:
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
    async def submit_job(request: Request, response: Response) -> dict[str, str]:
        form = None
        try:
            form = await parse_limited_upload_form(
                request,
                settings,
                max_raw_file_bytes=raw_input_limit,
                raw_extensions=raw_extensions,
            )
            token = secrets.token_urlsafe(32)
            result = await uploads.process_upload_form(
                request,
                form,
                deletion_digest=hashlib.sha256(token.encode()).digest(),
                settings=settings,
                enabled_operations=enabled_operations,
                office_families=office_families,
                raw_extensions=raw_extensions,
                raw_input_limit=raw_input_limit,
                credential_broker=credential_broker,
            )
            response.headers["Cache-Control"] = "no-store"
            response.set_cookie(
                "iloc_delete",
                token,
                path=result["status_url"],
                httponly=True,
                secure=request.url.scheme == "https",
                samesite="strict",
            )
            return result
        except (OSError, sqlite3.OperationalError) as exc:
            if not (
                (
                    isinstance(exc, OSError)
                    and exc.errno in {errno.ENOSPC, getattr(errno, "EDQUOT", -1)}
                )
                or getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_FULL
            ):
                raise
            language = request.headers.get("accept-language", "").lower()
            message = (
                "Espaço insuficiente no servidor. Libere espaço e tente novamente."
                if language.startswith("pt")
                else "The server is low on storage. Free space and try again."
            )
            raise HTTPException(
                status_code=507,
                detail={
                    "error": {
                        "code": "insufficient_storage",
                        "message": message,
                    }
                },
            ) from None
        finally:
            if form is not None:
                await form.close()

    @app.delete("/api/jobs/{job_id}")
    async def delete_result(job_id: UUID, request: Request) -> Response:
        normalized_id = str(job_id)
        token = request.cookies.get("iloc_delete")
        if (
            not token
            or request.headers.get("X-Delete-Result") != "1"
            or not revoke_result(
                settings.database_path, normalized_id, hashlib.sha256(token.encode()).digest()
            )
        ):
            raise HTTPException(status_code=404, detail={"error": {"code": "job_not_found"}})
        removed = await run_in_threadpool(_remove_revoked_result, settings, normalized_id)
        result = Response(
            status_code=204 if removed else 202, headers={"Cache-Control": "no-store"}
        )
        result.delete_cookie("iloc_delete", path=f"/api/jobs/{normalized_id}")
        return result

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
        job = get_visible_job(settings.database_path, normalized_id)
        if job is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": "Conversão não encontrada."}},
            )
        response: dict[str, Any] = {"job_id": normalized_id, "state": job["state"]}
        if job["state"] in {"succeeded", "failed"}:
            response["expires_at"] = job["expires_at"]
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
        job = get_visible_job(settings.database_path, normalized_id)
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
        return ResultFileResponse(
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
        job = get_visible_job(settings.database_path, normalized_id)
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
                with runtime._open_pdf(path) as document:
                    if not 1 <= page <= document.page_count:
                        raise ValueError("invalid_page")
                    selected = document[page - 1]
                    scale = min(1.0, 1000 / max(selected.rect.width, selected.rect.height))
                    return selected.get_pixmap(
                        matrix=runtime.pymupdf.Matrix(scale, scale), alpha=False
                    ).tobytes("png")

            preview = await run_in_threadpool(render_page)
        except (runtime.InvalidPdfError, RuntimeError, ValueError, ZeroDivisionError) as exc:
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
        job = get_visible_job(settings.database_path, normalized_id)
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
        return ResultFileResponse(
            path,
            filename=artifact["name"],
            media_type=media_type or "application/octet-stream",
            headers={"Cache-Control": "no-store"},
        )
