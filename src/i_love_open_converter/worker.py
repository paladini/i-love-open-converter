from __future__ import annotations

import logging
import os
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING
from zipfile import ZIP_DEFLATED, ZipFile

from .capabilities import CapabilityManifest, load_capability_manifest
from .config import Settings, get_settings
from .database import (
    WORKER_HEARTBEAT_INTERVAL_SECONDS,
    claim_next_job,
    delete_expired_jobs,
    find_expired_jobs,
    find_interrupted_jobs,
    initialize,
    mark_failed,
    mark_succeeded,
    record_worker_heartbeat,
    requeue_interrupted_jobs,
)
from .feature_runtime import (
    install_feature_exception_fallbacks,
    lazy_feature_attribute,
    load_feature_symbols,
)
from .files import safe_filename, safe_stem
from .secret_broker import (
    CredentialBrokerError,
    credential_socket_path,
    remove_legacy_password_sidecars,
    request_credentials,
)

if TYPE_CHECKING:
    from .heic_ops import (
        HeicConversionError,
        HeicImageTooLargeError,
        HeicUnavailableError,
        InvalidHeicError,
        convert_heic_to_image,
    )
    from .html_ops import HtmlConversionError, HtmlExternalResourceError, HtmlUnavailableError
    from .image_ops import (
        InvalidImageError,
        InvalidImageOptionsError,
        NoFacesDetectedError,
        NoPlatesDetectedError,
        UnsupportedImageError,
        create_animated_gif,
        inspect_image,
        process_image,
    )
    from .ocr_ops import NoOcrTextError, OcrProcessingError
    from .office_ops import OfficeConversionError, OfficeUnavailableError, convert_office
    from .pdf_ops import (
        ExcelConversionError,
        ExcelUnavailableError,
        InvalidPdfError,
        MarkdownConversionError,
        NoEmbeddedImagesError,
        NoSpreadsheetDataError,
        NoSummaryTextError,
        PdfPasswordError,
        PdfSignatureError,
        PowerPointConversionError,
        PowerPointUnavailableError,
        SummaryLimitError,
        WordConversionError,
        WordUnavailableError,
        process_pdf,
    )
    from .pdf_text_edit import PdfTextEditError
    from .pdf_translation import (
        NoTranslationTextError,
        TranslationLimitError,
        TranslationPageOverflowError,
        TranslationUnavailableError,
    )
    from .psd_ops import (
        InvalidPsdError,
        PsdConversionError,
        PsdUnavailableError,
        convert_psd_to_image,
    )
    from .raw_ops import (
        InvalidRawError,
        RawConversionError,
        RawImageTooLargeError,
        RawUnavailableError,
        convert_raw_to_jpeg,
    )
    from .svg_ops import (
        InvalidSvgError,
        SvgConversionError,
        SvgUnavailableError,
        convert_svg_to_image,
    )

logger = logging.getLogger(__name__)
PDF_INPUT_PASSWORD_OPERATIONS = frozenset({"pdf.merge", "pdf.split", "pdf.organize"})
DEFAULT_CAPABILITY_MANIFEST = load_capability_manifest()
FAMILIES = DEFAULT_CAPABILITY_MANIFEST.office_families
install_feature_exception_fallbacks(globals())


class CredentialHandoffExpired(Exception):
    """The in-memory password for an existing PDF password operation is gone."""


def _remove_signing_certificate_input(settings: Settings, job: dict) -> bool:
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


def _signature_error_message(code: str, language: str) -> str:
    messages = {
        "certificate_too_large": (
            "O certificado PKCS#12 excede o limite de 4 MiB."
            if language == "pt-BR"
            else "The PKCS#12 certificate exceeds the 4 MiB limit."
        ),
        "certificate_password_or_invalid": (
            "Não foi possível ler o certificado PKCS#12. Confira o arquivo e a senha."
            if language == "pt-BR"
            else "Could not read the PKCS#12 certificate. Check the file and password."
        ),
        "certificate_private_key_missing": (
            "O PKCS#12 não contém um certificado com chave privada."
            if language == "pt-BR"
            else "The PKCS#12 file does not contain a certificate with a private key."
        ),
        "certificate_algorithm_unsupported": (
            "A chave não é compatível. Use RSA de 2048 a 4096 bits ou ECDSA P-256, P-384 ou P-521."
            if language == "pt-BR"
            else "Unsupported key. Use RSA from 2048 to 4096 bits or ECDSA P-256, P-384 or P-521."
        ),
        "certificate_key_mismatch": (
            "A chave privada não corresponde ao certificado."
            if language == "pt-BR"
            else "The private key does not match the certificate."
        ),
        "certificate_not_yet_valid": (
            "O certificado ainda não está válido."
            if language == "pt-BR"
            else "The certificate is not valid yet."
        ),
        "certificate_expired": (
            "O certificado expirou." if language == "pt-BR" else "The certificate has expired."
        ),
        "certificate_key_usage_invalid": (
            "O certificado não permite assinatura digital de documentos."
            if language == "pt-BR"
            else "The certificate does not allow digital document signing."
        ),
        "certificate_extended_key_usage_invalid": (
            "O uso estendido do certificado não permite assinatura de documentos."
            if language == "pt-BR"
            else "The certificate's extended key usage does not allow document signing."
        ),
        "too_many_signatures": (
            "O PDF contém mais de 100 assinaturas, acima do limite desta ferramenta."
            if language == "pt-BR"
            else "The PDF contains more than 100 signatures, above this tool's limit."
        ),
        "signature_pdf_invalid": (
            "O PDF é inválido ou protegido por senha. Este fluxo não aceita PDFs protegidos."
            if language == "pt-BR"
            else (
                "The PDF is invalid or password-protected. "
                "This workflow does not support protected PDFs."
            )
        ),
        "signature_validation_failed": (
            "A assinatura gerada não passou na verificação local; nenhum PDF foi disponibilizado."
            if language == "pt-BR"
            else "The generated signature failed local verification; no PDF was made available."
        ),
        "signature_docmdp_rejected": (
            "A análise local da política de certificação não permite esta alteração; "
            "nenhum PDF foi disponibilizado."
            if language == "pt-BR"
            else (
                "Local certification-policy analysis does not allow this change; "
                "no PDF was made available."
            )
        ),
        "signature_docmdp_undetermined": (
            "Não foi possível determinar se a alteração respeita a política de certificação; "
            "nenhum PDF foi disponibilizado."
            if language == "pt-BR"
            else (
                "Could not determine whether this change follows the certification policy; "
                "no PDF was made available."
            )
        ),
        "certificate_cleanup_failed": (
            "Não foi possível remover o certificado temporário; "
            "o PDF assinado não foi disponibilizado."
            if language == "pt-BR"
            else (
                "The temporary certificate could not be removed; "
                "the signed PDF was not made available."
            )
        ),
        "invalid_signature_inputs": (
            "Selecione os arquivos PDF e PKCS#12 necessários."
            if language == "pt-BR"
            else "Select the required PDF and PKCS#12 files."
        ),
    }
    return messages.get(
        code,
        "Não foi possível processar as assinaturas do PDF."
        if language == "pt-BR"
        else "Could not process the PDF signatures.",
    )


def _pdf_text_edit_error_message(code: str, language: str) -> str:
    messages = {
        "invalid_options": (
            "As alterações de texto enviadas são inválidas."
            if language == "pt-BR"
            else "The submitted text edits are invalid."
        ),
        "invalid_page": (
            "A página selecionada não existe."
            if language == "pt-BR"
            else "The selected page does not exist."
        ),
        "signed_document": (
            "Este PDF contém assinaturas digitais. A edição invalidaria essas assinaturas."
            if language == "pt-BR"
            else "This PDF contains digital signatures. Editing would invalidate them."
        ),
        "signature_state_unknown": (
            "Não foi possível confirmar se este PDF contém assinaturas digitais. "
            "A edição foi bloqueada."
            if language == "pt-BR"
            else "The PDF signature state could not be confirmed, so editing was blocked."
        ),
        "tagged_document": (
            "Este PDF contém estrutura de acessibilidade que a edição não pode "
            "atualizar com segurança."
            if language == "pt-BR"
            else "This PDF has accessibility structure that this editor cannot update safely."
        ),
        "unsafe_selection": (
            "O trecho selecionado se sobrepõe a outro conteúdo e não pode ser "
            "editado com segurança."
            if language == "pt-BR"
            else "The selected text overlaps other content and cannot be edited safely."
        ),
        "stale_selection": (
            "O texto selecionado mudou. Escolha o trecho novamente."
            if language == "pt-BR"
            else "The selected text changed. Select it again."
        ),
        "unsupported_font": (
            "A fonte do trecho não permite inserir os caracteres escolhidos."
            if language == "pt-BR"
            else "The selected font cannot insert those characters."
        ),
        "too_many_text_runs": (
            "Esta página contém texto demais para editar aqui."
            if language == "pt-BR"
            else "This page has too many text runs to edit here."
        ),
        "replacement_too_wide": (
            "O novo texto é mais largo que o espaço original. Use um texto menor."
            if language == "pt-BR"
            else "The replacement is wider than the original space. Use shorter text."
        ),
        "no_change": (
            "O novo texto é igual ao texto atual."
            if language == "pt-BR"
            else "The replacement text is unchanged."
        ),
        "verification_failed": (
            "Não foi possível confirmar a remoção do texto original. "
            "O arquivo não foi disponibilizado."
            if language == "pt-BR"
            else (
                "The original text could not be confirmed as removed. "
                "The file was not made available."
            )
        ),
    }
    return messages.get(
        code,
        "Não foi possível editar este texto com segurança."
        if language == "pt-BR"
        else "This text could not be edited safely.",
    )


def process_one_job(
    settings: Settings, capability_manifest: CapabilityManifest | None = None
) -> bool:
    manifest = capability_manifest or DEFAULT_CAPABILITY_MANIFEST
    job = claim_next_job(settings.database_path)
    if job is None:
        return False

    job_id = job["id"]
    job_dir = settings.jobs_dir / job_id
    operation = job["operation"]
    operation_capability = manifest.operation(operation)
    handler = manifest.worker_handler(operation)
    if operation_capability is None or handler is None:
        options = job.get("options")
        language = options.get("language", "pt-BR") if isinstance(options, dict) else "pt-BR"
        message = (
            "Esta operação não está incluída na imagem configurada."
            if language == "pt-BR"
            else "This operation is not included in the configured image."
        )
        mark_failed(
            settings.database_path,
            job_id,
            "operation_unavailable",
            message,
            settings.job_retention_hours,
        )
        return True

    load_feature_symbols(operation_capability.modules, globals(), package=__package__)
    office_families = manifest.office_families
    pdf_input_passwords_submitted = bool(job["options"].get("_pdf_input_passwords_submitted"))
    try:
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
                for index, source_artifact in enumerate(source_artifacts, start=1):
                    source = (settings.data_dir / source_artifact["relative_path"]).resolve()
                    if not source.is_relative_to(settings.data_dir.resolve()):
                        raise InvalidImageError
                    stem = safe_stem(source_artifact["name"])
                    if any(name.rsplit(".", 1)[0] == stem for name, _, _ in generated):
                        stem = f"{stem}-{index}"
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
                            job["options"],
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
            credentials = None
            if operation in {
                "pdf.merge",
                "pdf.split",
                "pdf.organize",
                "pdf.protect",
                "pdf.unlock",
                "pdf.sign_certificate",
            }:
                try:
                    credentials = request_credentials(
                        credential_socket_path(settings.data_dir), job_id
                    )
                except CredentialBrokerError:
                    credentials = None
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
                job["options"],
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
        mark_succeeded(
            settings.database_path,
            job_id,
            [
                {
                    "name": output_name,
                    "relative_path": destination.relative_to(settings.data_dir).as_posix(),
                    "content_type": content_type,
                    "size_bytes": size_bytes,
                }
            ],
            settings.job_retention_hours,
        )
    except HtmlUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "html_unavailable",
            "HTML para PDF exige um worker Linux isolado da rede e do sistema de arquivos.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except HtmlExternalResourceError:
        mark_failed(
            settings.database_path,
            job_id,
            "html_external_resource",
            "O HTML usa recursos externos. Incorpore-os como data URI e tente novamente.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except HtmlConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "html_failed",
            "Não foi possível converter o HTML. Verifique o arquivo e os limites de processamento.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except OfficeUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "office_unavailable",
            "Conversor Office indisponível ou sem isolamento de rede e de arquivos.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except OfficeConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "office_failed",
            "Não foi possível converter o documento Office.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except NoFacesDetectedError:
        mark_failed(
            settings.database_path,
            job_id,
            "no_faces_detected",
            "Nenhum rosto foi detectado. Revise a imagem e tente novamente.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except NoPlatesDetectedError:
        mark_failed(
            settings.database_path,
            job_id,
            "no_plates_detected",
            "Nenhuma placa foi detectada. Confira a imagem ou selecione as regiões manualmente.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except InvalidSvgError:
        mark_failed(
            settings.database_path,
            job_id,
            "invalid_file",
            "O SVG não é válido ou usa recursos não suportados.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except SvgUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "svg_unavailable",
            "A conversão de SVG exige um worker Linux isolado.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except SvgConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "conversion_failed",
            "Não foi possível converter este SVG dentro dos limites locais.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except HeicImageTooLargeError:
        mark_failed(
            settings.database_path,
            job_id,
            "image_too_large",
            "A imagem HEIC/HEIF excede o limite de 40 MP ou a dimensão máxima.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except InvalidHeicError:
        mark_failed(
            settings.database_path,
            job_id,
            "invalid_file",
            (
                "O HEIC/HEIF está inválido, não tem uma imagem principal compatível "
                "ou contém mais de uma imagem."
            ),
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except HeicUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "heic_unavailable",
            "A conversão de HEIC exige um worker Linux isolado com o decodificador local.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except HeicConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "conversion_failed",
            "Não foi possível converter este HEIC/HEIF dentro dos limites locais.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except RawImageTooLargeError:
        mark_failed(
            settings.database_path,
            job_id,
            "raw_image_too_large",
            "A imagem RAW excede o limite de 40 MP ou a dimensão máxima.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except InvalidRawError:
        mark_failed(
            settings.database_path,
            job_id,
            "invalid_file",
            "O RAW está inválido, truncado ou não é compatível.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except RawUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "raw_unavailable",
            "A conversão RAW exige um worker Linux isolado com o decodificador local.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except RawConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "conversion_failed",
            "Não foi possível converter este RAW dentro dos limites locais.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except InvalidPsdError:
        mark_failed(
            settings.database_path,
            job_id,
            "invalid_file",
            "O PSD é inválido ou contém recursos não suportados.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except PsdUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "psd_unavailable",
            "A conversão de PSD exige um worker Linux isolado.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except PsdConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "conversion_failed",
            "Não foi possível converter este PSD dentro dos limites locais.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except NoOcrTextError:
        mark_failed(
            settings.database_path,
            job_id,
            "ocr_no_text",
            "Nenhum texto foi reconhecido. Confira a qualidade do documento.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except NoSummaryTextError:
        mark_failed(
            settings.database_path,
            job_id,
            "summary_no_text",
            "O PDF não contém texto selecionável. Execute OCR antes de gerar o resumo.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except SummaryLimitError:
        mark_failed(
            settings.database_path,
            job_id,
            "summary_too_large",
            "O PDF excede os limites do resumo local.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except NoTranslationTextError:
        mark_failed(
            settings.database_path,
            job_id,
            "translation_no_text",
            "O PDF não contém texto selecionável. Execute OCR antes de traduzir.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except TranslationLimitError:
        mark_failed(
            settings.database_path,
            job_id,
            "translation_too_large",
            "O PDF excede os limites da tradução local.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except TranslationPageOverflowError:
        mark_failed(
            settings.database_path,
            job_id,
            "translation_page_overflow",
            "O texto traduzido não cabe na página com tamanho legível.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except TranslationUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "translation_unavailable",
            "Os modelos locais de tradução não estão disponíveis.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except OcrProcessingError:
        mark_failed(
            settings.database_path,
            job_id,
            "ocr_failed",
            "Não foi possível reconhecer o PDF dentro dos limites de processamento.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except UnsupportedImageError:
        mark_failed(
            settings.database_path,
            job_id,
            "unsupported_format",
            "Formato de imagem não suportado.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except InvalidImageOptionsError:
        mark_failed(
            settings.database_path,
            job_id,
            "crop_out_of_bounds",
            "O recorte precisa caber dentro de cada imagem.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except InvalidImageError:
        mark_failed(
            settings.database_path,
            job_id,
            "invalid_file",
            "O arquivo não é uma imagem válida.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except NoEmbeddedImagesError:
        mark_failed(
            settings.database_path,
            job_id,
            "no_images",
            "O PDF não contém imagens extraíveis.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except WordUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "word_unavailable",
            "PDF para Word exige um worker Linux isolado da rede.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except PowerPointUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "powerpoint_unavailable",
            "PDF para PowerPoint exige um worker Linux isolado da rede.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except PowerPointConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "powerpoint_failed",
            "A conversão para PowerPoint falhou ou excedeu os limites de processamento.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except ExcelUnavailableError:
        mark_failed(
            settings.database_path,
            job_id,
            "excel_unavailable",
            "PDF para Excel exige um worker Linux isolado da rede.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except NoSpreadsheetDataError:
        mark_failed(
            settings.database_path,
            job_id,
            "no_extractable_data",
            "O PDF não contém tabelas detectadas nem texto selecionável.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except ExcelConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "excel_failed",
            "A extração para Excel falhou ou excedeu os limites de processamento.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except WordConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "word_failed",
            "A conversão Word falhou ou excedeu os limites de processamento.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except MarkdownConversionError:
        mark_failed(
            settings.database_path,
            job_id,
            "markdown_failed",
            "A conversão Markdown falhou ou excedeu os limites de processamento.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except CredentialHandoffExpired:
        mark_failed(
            settings.database_path,
            job_id,
            "credential_handoff_expired",
            (
                "A senha temporária do certificado expirou. Envie os arquivos e a senha novamente."
                if job["options"].get("language") == "pt-BR"
                else (
                    "The temporary certificate password expired. "
                    "Upload the files and password again."
                )
            )
            if job["operation"] == "pdf.sign_certificate"
            else "A senha temporária expirou. Envie o arquivo e a senha novamente.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except PdfTextEditError as exc:
        language = job["options"].get("language", "en")
        mark_failed(
            settings.database_path,
            job_id,
            exc.code,
            _pdf_text_edit_error_message(exc.code, language),
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except PdfSignatureError as exc:
        language = job["options"].get("language", "en")
        mark_failed(
            settings.database_path,
            job_id,
            exc.code,
            _signature_error_message(exc.code, language),
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except PdfPasswordError as exc:
        if (
            job["operation"] in PDF_INPUT_PASSWORD_OPERATIONS
            and credentials is None
            and pdf_input_passwords_submitted
        ):
            error_code = "credential_handoff_expired"
            message = "A senha temporária expirou. Envie os arquivos e as senhas novamente."
        else:
            filename = safe_filename(exc.filename or "document.pdf")
            error_code = exc.code
            if exc.code == "pdf_password_invalid":
                message = (
                    f'A senha do arquivo "{filename}" não foi aceita. '
                    "Confira a senha e envie novamente."
                )
            else:
                message = f'Informe a senha do arquivo "{filename}" e envie o PDF novamente.'
        mark_failed(
            settings.database_path,
            job_id,
            error_code,
            message,
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except InvalidPdfError:
        mark_failed(
            settings.database_path,
            job_id,
            "invalid_file",
            "O arquivo PDF está inválido ou protegido por senha.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    except Exception:
        if job["operation"] in {
            "pdf.protect",
            "pdf.unlock",
            "pdf.sign_certificate",
            "pdf.verify_signature",
        }:
            logger.error("Unexpected sensitive PDF processing failure for job %s", job_id)
        else:
            logger.exception("Unexpected processing failure for job %s", job_id)
        mark_failed(
            settings.database_path,
            job_id,
            "processing_failed",
            "Não foi possível processar este arquivo.",
            settings.job_retention_hours,
        )
        shutil.rmtree(job_dir / "output", ignore_errors=True)
    finally:
        if job["operation"] == "pdf.sign_certificate":
            _remove_signing_certificate_input(settings, job)
    return True


def cleanup_expired_jobs(settings: Settings) -> int:
    jobs_root = settings.jobs_dir.resolve()
    expired = find_expired_jobs(settings.database_path)
    deleted: list[str] = []
    for job_id in expired:
        job_dir = (jobs_root / job_id).resolve()
        if job_dir == jobs_root or not job_dir.is_relative_to(jobs_root):
            continue
        try:
            shutil.rmtree(job_dir, ignore_errors=False)
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception("Could not remove expired job files for %s", job_id)
            continue
        deleted.append(job_id)
    return delete_expired_jobs(settings.database_path, deleted)


def recover_interrupted_jobs(settings: Settings) -> int:
    jobs_root = settings.jobs_dir.resolve()
    interrupted = find_interrupted_jobs(settings.database_path)
    requeued: list[str] = []
    for job_id in interrupted:
        job_dir = (jobs_root / job_id).resolve()
        output_dir = (job_dir / "output").resolve()
        if job_dir == jobs_root or not job_dir.is_relative_to(jobs_root):
            continue
        try:
            shutil.rmtree(output_dir, ignore_errors=False)
        except FileNotFoundError:
            pass
        except OSError:
            logger.exception("Could not clear partial output for interrupted job %s", job_id)
            continue
        requeued.append(job_id)
    return requeue_interrupted_jobs(settings.database_path, requeued, settings.job_retention_hours)


def _write_worker_heartbeats(
    database_path: Path, stop_event: threading.Event, interval_seconds: float
) -> None:
    while not stop_event.is_set():
        try:
            record_worker_heartbeat(database_path)
        except Exception:
            logger.exception("Could not update worker heartbeat")
        if stop_event.wait(timeout=interval_seconds):
            break


def start_worker_heartbeat(
    database_path: Path, *, interval_seconds: float = WORKER_HEARTBEAT_INTERVAL_SECONDS
) -> tuple[threading.Event, threading.Thread]:
    stop_event = threading.Event()
    thread = threading.Thread(
        target=_write_worker_heartbeats,
        args=(database_path, stop_event, interval_seconds),
        name="worker-heartbeat",
        daemon=True,
    )
    thread.start()
    return stop_event, thread


def run_worker(settings: Settings, *, stop_event: threading.Event | None = None) -> None:
    shutdown = stop_event or threading.Event()
    heartbeat_stop, heartbeat_thread = start_worker_heartbeat(
        settings.database_path, interval_seconds=WORKER_HEARTBEAT_INTERVAL_SECONDS
    )
    try:
        while not shutdown.is_set():
            removed = cleanup_expired_jobs(settings)
            if removed:
                logger.info("Removed %s expired conversion jobs", removed)
            if not process_one_job(settings):
                shutdown.wait(timeout=settings.worker_poll_seconds)
    finally:
        heartbeat_stop.set()
        heartbeat_thread.join(timeout=1)


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
    settings = get_settings()
    settings.prepare()
    remove_legacy_password_sidecars(settings.jobs_dir)
    initialize(settings.database_path)
    recovered = recover_interrupted_jobs(settings)
    if recovered:
        logger.info("Requeued %s interrupted conversion jobs", recovered)
    logger.info("Worker started; waiting for conversion jobs")
    run_worker(settings)


if __name__ == "__main__":
    main()


def __getattr__(name: str) -> object:
    return lazy_feature_attribute(name, package=__package__)
