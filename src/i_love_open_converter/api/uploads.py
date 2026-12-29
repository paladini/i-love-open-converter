from __future__ import annotations

import errno
import os
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData

from .. import http_runtime as runtime
from ..config import Settings
from ..database import create_job
from ..files import safe_filename
from ..http_runtime import (
    PDF_INPUT_PASSWORD_OPERATIONS,
    _pdf_password_http_error,
    _restrict_certificate_file_acl,
)
from ..secret_broker import CredentialBroker
from .upload_options import validate_upload_options


async def process_upload_form(
    request: Request,
    form: FormData,
    *,
    settings: Settings,
    enabled_operations: frozenset[str],
    office_families: Mapping[str, frozenset[str]],
    raw_extensions: frozenset[str],
    raw_input_limit: int,
    credential_broker: CredentialBroker,
    deletion_digest: bytes,
) -> dict[str, str]:
    validated = await validate_upload_options(
        request,
        form,
        settings=settings,
        enabled_operations=enabled_operations,
        office_families=office_families,
    )
    operation = validated.operation
    files = validated.files
    validated_options = validated.options
    url_mode = validated.url_mode
    image_watermark_kind = validated.image_watermark_kind
    watermark_kind = validated.watermark_kind
    secret = validated.secret
    pdf_input_passwords = validated.pdf_input_passwords
    job_id = str(uuid4())
    job_dir = settings.jobs_dir / job_id
    input_dir = job_dir / "input"
    # Leave headroom for SQLite metadata and cleanup even on small volumes.
    # This is a preflight only. Concurrent writes can still exhaust the disk.
    upload_size = sum(upload.size or 0 for upload in files)
    if shutil.disk_usage(settings.jobs_dir).free < upload_size + 1024 * 1024:
        raise OSError(errno.ENOSPC, "Insufficient job storage")
    job_dir.mkdir()
    stored: list[dict[str, Any]] = []
    pdf_page_counts: list[int] = []
    total_size = 0
    try:
        input_dir.mkdir()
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
                    if is_html_operation and file_size > (
                        runtime.MAX_URL_TOTAL_BYTES if url_mode else runtime.MAX_HTML_BYTES
                    ):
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
                    if is_certificate_upload and file_size > runtime.MAX_PKCS12_BYTES:
                        raise HTTPException(
                            status_code=413,
                            detail={
                                "error": {
                                    "code": "file_too_large",
                                    "message": ("O certificado PKCS#12 excede o limite de 4 MiB."),
                                }
                            },
                        )
                    if operation == "image.from_heic" and file_size > runtime.MAX_HEIC_INPUT_BYTES:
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
                    if operation == "image.from_svg" and file_size > runtime.MAX_SVG_BYTES:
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
            if operation in runtime.FAMILIES:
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
                        else runtime.inspect_protected_pdf(destination, secret or "")
                        if operation == "pdf.unlock"
                        else runtime.inspect_pdf(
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
                                    "message": "O PDF excede os limites de tamanho da operação.",
                                }
                            },
                        )
                except runtime.PdfPasswordError as exc:
                    raise _pdf_password_http_error(exc, original_name, index) from exc
                except runtime.InvalidPdfError as exc:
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
                        page_ranges = runtime.validate_page_ranges(
                            validated_options["ranges"], page_count
                        )
                    except runtime.InvalidPdfError as exc:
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
                        > runtime.MAX_SPLIT_PAGE_OUTPUTS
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
                if operation == "pdf.ocr" and page_count > runtime.MAX_OCR_PAGES:
                    raise HTTPException(
                        status_code=422,
                        detail={
                            "error": {
                                "code": "page_limit_exceeded",
                                "message": "O PDF pode ter no máximo 20 páginas para OCR.",
                            }
                        },
                    )
                if validated_options.get("ocr") and page_count > runtime.MAX_OCR_PAGES:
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
                        runtime.validate_crop_options(validated_options, page_count)
                    except runtime.InvalidPdfError as exc:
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
                        runtime.validate_redactions(validated_options, page_count)
                    except runtime.InvalidPdfError as exc:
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
                        with runtime.pymupdf.open(destination) as document:
                            runtime.validate_form_updates(document, validated_options["updates"])
                            runtime.validate_form_fields(document, validated_options["create"])
                    except runtime.InvalidPdfError as exc:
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
                        runtime.validate_edit_options(validated_options, page_count)
                    except runtime.InvalidPdfError as exc:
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
                        validated_options["changes"] = runtime.validate_pdf_text_edit_options(
                            validated_options, page_count
                        )
                    except runtime.PdfTextEditError as exc:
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
                    width, height = runtime.inspect_svg(destination)
                except runtime.InvalidSvgError as exc:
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
                    width, height = runtime.inspect_psd(destination)
                except runtime.InvalidPsdError as exc:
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
                    runtime.inspect_heic_header(destination)
                except runtime.InvalidHeicError as exc:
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
                        width, height = runtime.inspect_scan_dimensions(destination)
                        scan_config = validated_options["scan_pages"][index]
                        if (
                            width > runtime.MAX_SCAN_SIDE
                            or height > runtime.MAX_SCAN_SIDE
                            or width * height > runtime.MAX_SCAN_PIXELS
                        ):
                            raise runtime.InvalidScanImageError
                        if scan_config["corners"] is not None:
                            runtime.validate_corners_for_image(
                                runtime.validate_normalized_corners(scan_config["corners"]),
                                width,
                                height,
                            )
                    except runtime.InvalidScanImageError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={"error": {"code": "scan_image_too_large"}},
                        ) from exc
                    except runtime.InvalidScanOptionsError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={"error": {"code": "invalid_options"}},
                        ) from exc
                try:
                    image_format, content_type = runtime.inspect_image(destination)
                except runtime.UnsupportedImageError as exc:
                    raise HTTPException(
                        status_code=415,
                        detail={
                            "error": {
                                "code": "unsupported_format",
                                "message": "Formato de imagem não suportado.",
                            }
                        },
                    ) from exc
                except runtime.InvalidImageError as exc:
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
                    image_format not in runtime.INPUT_FORMATS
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
                        width, height = runtime.inspect_image_dimensions(destination)
                    except runtime.InvalidImageError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={"error": {"code": "invalid_file"}},
                        ) from exc
                    scale = validated_options["scale"]
                    if width * scale * height * scale > runtime.MAX_UPSCALE_PIXELS:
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
                        width, height = runtime.inspect_image_dimensions(destination)
                    except runtime.InvalidImageError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={"error": {"code": "invalid_file"}},
                        ) from exc
                    if width * height > runtime.MAX_BACKGROUND_REMOVAL_PIXELS:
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
                        width, height = runtime.inspect_image_dimensions(destination)
                    except runtime.InvalidImageError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={"error": {"code": "invalid_file"}},
                        ) from exc
                    if width * height > runtime.MAX_FACE_BLUR_PIXELS:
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
                        width, height = runtime.inspect_image_dimensions(destination)
                    except runtime.InvalidImageError as exc:
                        raise HTTPException(
                            status_code=422,
                            detail={"error": {"code": "invalid_file"}},
                        ) from exc
                    if width * height > runtime.MAX_PRIVACY_BLUR_PIXELS:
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
                            runtime.validate_image_blur_regions(
                                validated_options.get("regions"), width, height
                            )
                        except runtime.InvalidImageOptionsError as exc:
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
            except runtime.CredentialCapacityError as exc:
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
            except runtime.CredentialBrokerError as exc:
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
            deletion_digest=deletion_digest,
        )
    except Exception:
        credential_broker.discard(job_id)
        shutil.rmtree(job_dir, ignore_errors=True)
        raise
    finally:
        for upload in files:
            await upload.close()

    return {"job_id": job_id, "state": "queued", "status_url": f"/api/jobs/{job_id}"}
