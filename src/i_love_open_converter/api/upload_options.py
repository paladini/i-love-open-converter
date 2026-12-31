from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any, cast

from fastapi import HTTPException, Request
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, Headers, UploadFile

from .. import http_runtime as runtime
from ..config import Settings
from ..files import safe_filename
from ..http_runtime import (
    _URL_FETCH_SLOTS,
    MAX_CERTIFICATE_PASSPHRASE_BYTES,
    PDF_INPUT_PASSWORD_OPERATIONS,
    SIGNATURE_REPORT_OPERATIONS,
    _parse_integer_option,
    _parse_watermark_placement,
    _validate_pdf_input_password,
)


@dataclass
class ValidatedUpload:
    operation: str
    files: list[UploadFile]
    options: dict[str, Any]
    url_mode: bool
    image_watermark_kind: str | None
    watermark_kind: str | None
    secret: str | None
    pdf_input_passwords: list[str | None]


async def validate_upload_options(
    request: Request,
    form: FormData,
    *,
    settings: Settings,
    enabled_operations: frozenset[str],
    office_families: Mapping[str, frozenset[str]],
) -> ValidatedUpload:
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
    if url_mode and not settings.allow_url_capture:
        raise HTTPException(
            status_code=403,
            detail={
                "error": {"code": "url_capture_disabled", "message": "URL capture is disabled."}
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
            detail={"error": {"code": "invalid_options", "message": "As opções não são válidas."}},
        ) from exc
    if not isinstance(parsed_options, dict):
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "invalid_options", "message": "As opções não são válidas."}},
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
                    or Path(safe_filename(files[1].filename or "certificate.p12")).suffix.lower()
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
            set(parsed_options) - {"rotations", "page_size", "orientation", "margin", "scan_pages"}
            or not isinstance(rotations, list)
            or len(rotations) != len(files)
            or any(type(value) is not int or value not in {0, 90, 180, 270} for value in rotations)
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
            if (
                "scan" not in request.app.state.capability_manifest.operations[operation].modules
                or not isinstance(scan_pages, list)
                or len(scan_pages) != len(files)
            ):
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
                    or page_options["preset"] not in runtime.SCAN_PRESETS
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
                        normalized_corners = runtime.validate_normalized_corners(raw_page_corners)
                    except runtime.InvalidScanOptionsError as exc:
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
            if watermark_upload is None or not 1 <= len(files) <= settings.max_files_per_job - 1:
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
        if isinstance(opacity, bool) or not str(opacity).isdigit() or not 10 <= int(opacity) <= 100:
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
    if operation == "image.blur_regions" and len(files) != 1:
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "invalid_options", "message": "Selecione uma imagem."}},
        )
    if operation == "pdf.merge" and not 2 <= len(files) <= settings.max_files_per_job:
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "invalid_options", "message": "Selecione de 2 a 10 PDFs."}},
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
            or filter_name not in runtime.EDITOR_FILTERS
            or frame not in runtime.EDITOR_FRAMES
            or not isinstance(text, str)
            or len(text) > 80
            or text_size not in runtime.EDITOR_SIZES
            or text_position not in runtime.EDITOR_POSITIONS
            or text_color not in runtime.EDITOR_COLORS
            or isinstance(text_opacity, bool)
            or not str(text_opacity).isdigit()
            or not 10 <= int(text_opacity) <= 100
            or frame_color not in runtime.EDITOR_COLORS
            or sticker not in runtime.EDITOR_STICKERS
            or sticker_position not in runtime.EDITOR_POSITIONS
            or sticker_size not in runtime.EDITOR_SIZES
            or sticker_color not in runtime.EDITOR_COLORS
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
    if operation == "pdf.pdfa" and not runtime.pdfa_available():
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
                detail={"error": {"code": "invalid_options", "message": "Selecione dois PDFs."}},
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
            if "pdf-ocr" not in request.app.state.capability_manifest.included_pack_ids:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "ocr_unavailable",
                            "message": (
                                "OCR não está instalado neste perfil. / "
                                "OCR is not installed in this profile."
                            ),
                        }
                    },
                )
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
        validated_options.update(source_language=source_language, target_language=target_language)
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
                html_snapshot = await run_in_threadpool(
                    runtime.fetch_public_html, url_input.strip()
                )
            finally:
                _URL_FETCH_SLOTS.release()
        except runtime.UrlSnapshotTooLargeError as exc:
            raise HTTPException(
                status_code=413,
                detail={
                    "error": {
                        "code": "request_too_large",
                        "message": "A pÃ¡gina excede os limites de captura.",
                    }
                },
            ) from exc
        except runtime.UrlSnapshotUnsupportedError as exc:
            raise HTTPException(
                status_code=415,
                detail={
                    "error": {
                        "code": "unsupported_format",
                        "message": "A URL must return an HTML page.",
                    }
                },
            ) from exc
        except runtime.UrlSnapshotError as exc:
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
        pdf_input_passwords = [_validate_pdf_input_password(value) for value in raw_pdf_passwords]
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
            "JPEG" if operation in {"image.meme", "image.from_heic", "image.from_raw"} else "PNG"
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
                if isinstance(raw, bool) or not str(raw).isdigit() or not 1 <= int(raw) <= 10000:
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
                    detail={"error": {"code": "invalid_options", "message": "Opções inválidas."}},
                )
            validated_options["keep_aspect"] = keep_aspect
    if operation == "image.crop":
        try:
            validated_options.update(runtime.validate_image_crop_options(parsed_options))
        except runtime.InvalidImageOptionsError as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Recorte inválido."}},
            ) from exc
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
                    detail={"error": {"code": "invalid_options", "message": "Ângulo inválido."}},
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
                    detail={"error": {"code": "invalid_options", "message": "Ângulo inválido."}},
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
                detail={"error": {"code": "invalid_options", "message": "Assinatura inválida."}},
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
            changes = runtime.validate_pdf_text_edit_options(
                {"changes": parsed_options.get("changes"), "language": language}, None
            )
        except runtime.PdfTextEditError as exc:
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
        if isinstance(quality, bool) or not str(quality).isdigit() or not 1 <= int(quality) <= 100:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_options", "message": "Qualidade inválida."}},
            )
        validated_options["quality"] = int(quality)

    return ValidatedUpload(
        operation,
        files,
        validated_options,
        url_mode,
        image_watermark_kind,
        watermark_kind,
        cast(str | None, secret),
        pdf_input_passwords,
    )
