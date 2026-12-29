from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from zipfile import ZIP_DEFLATED, ZipFile

from .capabilities import CapabilityManifest, load_capability_manifest
from .config import Settings
from .feature_runtime import (
    install_feature_exception_fallbacks,
    lazy_feature_attribute,
    load_feature_symbols,
)
from .files import safe_stem
from .job_types import JobRecord
from .secret_broker import (
    CredentialBrokerError,
    credential_socket_path,
    request_credentials,
)

if TYPE_CHECKING:
    from .heic_ops import (
        convert_heic_to_image,
    )
    from .image_ops import (
        InvalidImageError,
        UnsupportedImageError,
        create_animated_gif,
        inspect_image,
        process_image,
    )
    from .office_ops import OfficeConversionError, convert_office
    from .pdf_ops import (
        InvalidPdfError,
        PdfSignatureError,
        process_pdf,
    )
    from .psd_ops import (
        convert_psd_to_image,
    )
    from .raw_ops import (
        convert_raw_to_jpeg,
    )
    from .svg_ops import (
        convert_svg_to_image,
    )

logger = logging.getLogger(__name__)
PDF_INPUT_PASSWORD_OPERATIONS = frozenset({"pdf.merge", "pdf.split", "pdf.organize"})
DEFAULT_CAPABILITY_MANIFEST = load_capability_manifest()
FAMILIES = DEFAULT_CAPABILITY_MANIFEST.office_families
install_feature_exception_fallbacks(globals())


class CredentialHandoffExpired(Exception):
    """The in-memory password for an existing PDF password operation is gone."""


def _remove_signing_certificate_input(settings: Settings, job: JobRecord) -> bool:
    job_root = (settings.jobs_dir / job["id"]).resolve()
    input_root = (job_root / "input").resolve()
    data_root = settings.data_dir.resolve()
    successful = True
    for artifact in job.get("artifacts", []):
        if artifact.get("role") != "input":
            continue
        if os.path.splitext(artifact.get("name", ""))[1].lower() not in {".p12", ".pfx"}:
            continue
        path = (data_root / artifact["relative_path"]).resolve()
        if not path.is_relative_to(input_root) or not path.is_relative_to(data_root):
            continue
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.error("Could not remove temporary certificate for job %s", job["id"])
            successful = False
    return successful


def load_job_credentials(settings: Settings, job: JobRecord) -> dict | None:
    if job["operation"] not in {
        "pdf.merge",
        "pdf.split",
        "pdf.organize",
        "pdf.protect",
        "pdf.unlock",
        "pdf.sign_certificate",
    }:
        return None
    try:
        return request_credentials(credential_socket_path(settings.data_dir), job["id"])
    except CredentialBrokerError:
        return None


def dispatch_conversion(
    settings: Settings,
    job: JobRecord,
    job_dir: Path,
    manifest: CapabilityManifest,
    handler: str,
    modules: tuple[str, ...],
    credentials: dict | None,
) -> tuple[Path, str, str, int]:
    load_feature_symbols(modules, globals(), package=__package__ or "i_love_open_converter")
    office_families = manifest.office_families
    operation = job["operation"]
    if handler == "office":
        if operation not in office_families:
            raise OfficeConversionError
        inputs = [item for item in job["artifacts"] if item["role"] == "input"]
        if len(inputs) != 1:
            raise OfficeConversionError
        source = (settings.data_dir / inputs[0]["relative_path"]).resolve()
        if not source.is_relative_to(settings.data_dir.resolve()):
            raise OfficeConversionError
        destination = convert_office(source, job_dir / "output")
        output_name = destination.name
        content_type = "application/pdf"
        size_bytes = destination.stat().st_size
    elif handler == "image":
        input_artifacts = [item for item in job["artifacts"] if item["role"] == "input"]
        if not input_artifacts:
            raise InvalidImageError
        output_dir = job_dir / "output"
        output_dir.mkdir(parents=True, exist_ok=True)
        output_format = str(job["options"].get("format", "PNG")).upper()
        extension = "jpg" if output_format in {"JPEG", "JPG"} else output_format.lower()
        generated: list[tuple[str, str, int]] = []
        if job["operation"] == "image.from_jpg" and output_format == "GIF":
            sources = []
            for artifact in input_artifacts:
                source = (settings.data_dir / artifact["relative_path"]).resolve()
                if not source.is_relative_to(settings.data_dir.resolve()):
                    raise InvalidImageError
                if inspect_image(source)[0] != "JPEG":
                    raise UnsupportedImageError
                sources.append(source)
            output_name = f"{safe_stem(input_artifacts[0]['name'])}.gif"
            destination = output_dir / output_name
            content_type, size_bytes = create_animated_gif(sources, destination)
            generated.append((output_name, content_type, size_bytes))
        else:
            source_count = int(job["options"].get("source_count", len(input_artifacts)))
            if not 1 <= source_count <= len(input_artifacts):
                raise InvalidImageError
            source_artifacts = input_artifacts[:source_count]
            watermark_path = None
            if job["operation"] == "image.watermark" and job["options"].get("kind") == "image":
                if source_count != len(input_artifacts) - 1:
                    raise InvalidImageError
                watermark_path = (
                    settings.data_dir / input_artifacts[-1]["relative_path"]
                ).resolve()
                if not watermark_path.is_relative_to(settings.data_dir.resolve()):
                    raise InvalidImageError
            used_stems: set[str] = set()
            for index, source_artifact in enumerate(source_artifacts, start=1):
                source = (settings.data_dir / source_artifact["relative_path"]).resolve()
                if not source.is_relative_to(settings.data_dir.resolve()):
                    raise InvalidImageError
                base = safe_stem(source_artifact["name"])
                stem = base
                suffix = index
                # ZIP entries also need to coexist on case-insensitive filesystems.
                while stem.casefold() in used_stems:
                    stem = f"{base}-{suffix}"
                    suffix += 1
                used_stems.add(stem.casefold())
                output_name = f"{stem}.{extension}"
                destination = output_dir / output_name
                if job["operation"] == "image.from_svg":
                    content_type, size_bytes = convert_svg_to_image(
                        source,
                        destination,
                        output_format,
                        int(job["options"]["width"]),
                        int(job["options"]["height"]),
                    )
                elif job["operation"] == "image.from_heic":
                    content_type, size_bytes = convert_heic_to_image(
                        source,
                        destination,
                        output_format,
                    )
                elif job["operation"] == "image.from_raw":
                    content_type, size_bytes = convert_raw_to_jpeg(
                        source,
                        destination,
                        output_format,
                    )
                elif job["operation"] == "image.from_psd":
                    content_type, size_bytes = convert_psd_to_image(
                        source,
                        destination,
                        output_format,
                        int(job["options"]["width"]),
                        int(job["options"]["height"]),
                    )
                else:
                    content_type, size_bytes = process_image(
                        source,
                        destination,
                        job["operation"],
                        cast(dict[str, Any], job["options"]),
                        watermark_path=watermark_path,
                    )
                generated.append((output_name, content_type, size_bytes))
        if len(generated) == 1:
            output_name, content_type, size_bytes = generated[0]
        else:
            output_name = "converted-images.zip"
            destination = output_dir / output_name
            with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
                for name, _, _ in generated:
                    archive.write(output_dir / name, arcname=name)
                    (output_dir / name).unlink()
            content_type = "application/zip"
            size_bytes = destination.stat().st_size
    elif handler == "pdf":
        input_artifacts = [item for item in job["artifacts"] if item["role"] == "input"]
        sources = []
        for artifact in input_artifacts:
            source = (settings.data_dir / artifact["relative_path"]).resolve()
            if not source.is_relative_to(settings.data_dir.resolve()):
                raise InvalidPdfError
            sources.append((source, artifact["name"]))
        output_dir = job_dir / "output"
        operation = job["operation"]
        if operation == "image.to_pdf" and "scan_pages" in job["options"] and "scan" not in modules:
            raise InvalidPdfError
        if (
            operation
            in {
                "pdf.protect",
                "pdf.unlock",
                "pdf.sign_certificate",
            }
            and not credentials
        ):
            raise CredentialHandoffExpired
        secret = credentials.get("password") if credentials else None
        pdf_passwords = credentials.get("pdf_passwords") if credentials else None
        paths, content_type = process_pdf(
            operation,
            sources,
            cast(dict[str, Any], job["options"]),
            output_dir,
            secret,
            pdf_passwords,
        )
        split_as_archive = (
            job["operation"] == "pdf.split"
            and job["options"].get("split_mode", "ranges") != "extract"
        )
        if (
            len(paths) > 1
            or split_as_archive
            or job["operation"]
            in {
                "pdf.to_image",
                "pdf.extract_images",
                "pdf.to_markdown",
            }
        ):
            output_name = "converted-files.zip"
            destination = output_dir / output_name
            with ZipFile(destination, "w", ZIP_DEFLATED) as archive:
                for path in paths:
                    archive.write(path, arcname=path.name)
                    path.unlink()
            content_type = "application/zip"
        else:
            destination = paths[0]
            output_name = destination.name
        size_bytes = destination.stat().st_size
        if job["operation"] == "pdf.sign_certificate" and not _remove_signing_certificate_input(
            settings, job
        ):
            raise PdfSignatureError("certificate_cleanup_failed")
    else:
        raise RuntimeError(f"Unsupported capability handler {handler!r} for {operation!r}.")

    return destination, output_name, content_type, size_bytes


def __getattr__(name: str) -> object:
    return lazy_feature_attribute(name, package=__package__ or "i_love_open_converter")
