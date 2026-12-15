from __future__ import annotations

import json
import logging
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MAX_PKCS12_BYTES = 4 * 1024 * 1024
MAX_SIGNATURES = 100
DOCUMENT_SIGNING_EKU_OID = "1.3.6.1.5.5.7.3.36"


class PdfSignatureError(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _load_signer(data: bytes, passphrase: str | None):
    from cryptography import x509
    from cryptography.exceptions import UnsupportedAlgorithm
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec, rsa
    from cryptography.hazmat.primitives.serialization import pkcs12
    from cryptography.x509.oid import ObjectIdentifier
    from pyhanko.sign import signers

    if len(data) > MAX_PKCS12_BYTES:
        raise PdfSignatureError("certificate_too_large")
    encoded_passphrase = passphrase.encode("utf-8") if passphrase is not None else None
    passphrase_candidates = [encoded_passphrase]
    if encoded_passphrase == b"":
        passphrase_candidates.append(None)

    parsed: tuple[Any, Any, list[Any] | None] | None = None
    used_passphrase: bytes | None = None
    for candidate in passphrase_candidates:
        try:
            parsed = pkcs12.load_key_and_certificates(data, candidate)
            used_passphrase = candidate
            break
        except ValueError, TypeError, UnsupportedAlgorithm:
            continue
    if parsed is None:
        raise PdfSignatureError("certificate_password_or_invalid")

    # PyHanko reloads this PKCS#12 archive and registers its embedded certificate chain.
    private_key, certificate, _chain = parsed
    if private_key is None or certificate is None:
        raise PdfSignatureError("certificate_private_key_missing")

    if isinstance(private_key, rsa.RSAPrivateKey):
        key_size = private_key.key_size
        if not 2048 <= key_size <= 4096:
            raise PdfSignatureError("certificate_algorithm_unsupported")
    elif isinstance(private_key, ec.EllipticCurvePrivateKey):
        if private_key.curve.name not in {"secp256r1", "secp384r1", "secp521r1"}:
            raise PdfSignatureError("certificate_algorithm_unsupported")
    else:
        raise PdfSignatureError("certificate_algorithm_unsupported")

    public_format = serialization.PublicFormat.SubjectPublicKeyInfo
    encoding = serialization.Encoding.DER
    key_public = private_key.public_key().public_bytes(encoding, public_format)
    cert_public = certificate.public_key().public_bytes(encoding, public_format)
    if key_public != cert_public:
        raise PdfSignatureError("certificate_key_mismatch")

    now = datetime.now(UTC)
    if now < certificate.not_valid_before_utc:
        raise PdfSignatureError("certificate_not_yet_valid")
    if now > certificate.not_valid_after_utc:
        raise PdfSignatureError("certificate_expired")

    try:
        key_usage = certificate.extensions.get_extension_for_class(x509.KeyUsage).value
    except x509.ExtensionNotFound:
        key_usage = None
    if key_usage is not None and not (key_usage.digital_signature or key_usage.content_commitment):
        raise PdfSignatureError("certificate_key_usage_invalid")

    try:
        extended_key_usage = certificate.extensions.get_extension_for_class(
            x509.ExtendedKeyUsage
        ).value
    except x509.ExtensionNotFound:
        extended_key_usage = None
    if (
        extended_key_usage is not None
        and ObjectIdentifier(DOCUMENT_SIGNING_EKU_OID) not in extended_key_usage
    ):
        raise PdfSignatureError("certificate_extended_key_usage_invalid")

    try:
        signer = signers.SimpleSigner.load_pkcs12_data(
            data, other_certs=[], passphrase=used_passphrase
        )
    except Exception:
        raise PdfSignatureError("certificate_password_or_invalid") from None
    return signer, certificate


def _status_report(signature: Any, status: Any) -> dict[str, Any]:
    from pyhanko.sign.validation.status import ModificationLevel, SignatureCoverageLevel

    if status.coverage is SignatureCoverageLevel.ENTIRE_FILE:
        coverage = "entire_file"
    elif status.coverage is SignatureCoverageLevel.ENTIRE_REVISION:
        coverage = "signed_revision"
    elif status.coverage is SignatureCoverageLevel.CONTIGUOUS_BLOCK_FROM_START:
        coverage = "partial"
    else:
        coverage = "unknown"

    if status.modification_level is None:
        changes = "unknown"
    elif status.modification_level is ModificationLevel.NONE:
        changes = "none_detected"
    else:
        changes = "detected"

    certificate = status.signing_cert
    subject = certificate.subject.human_friendly if certificate is not None else None
    signature_validity = (status.intact, status.valid)
    if False in signature_validity:
        integrity = "invalid"
    elif all(value is True for value in signature_validity):
        integrity = "intact"
    else:
        integrity = "unknown"
    return {
        "field_name": str(signature.field_name)[:256],
        "signer": str(subject)[:512] if subject is not None else None,
        "integrity": integrity,
        "coverage": coverage,
        "changes_since_signature": changes,
        "docmdp_status": _docmdp_status(signature, status),
        "trust": "not_evaluated",
        "certificate_validity": "not_evaluated",
    }


def _docmdp_status(signature: Any, status: Any | None) -> str:
    try:
        if signature.docmdp_level is None:
            return "not_applicable"
    except Exception:
        return "unknown"
    if status is None or status.docmdp_ok is None:
        return "unknown"
    return "allowed" if status.docmdp_ok else "rejected"


def _signature_report(pdf_path: Path) -> dict[str, Any]:
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    try:
        with _quiet_pyhanko_logs(), pdf_path.open("rb") as source:
            reader = PdfFileReader(source)
            signatures = reader.embedded_signatures
            if len(signatures) > MAX_SIGNATURES:
                raise PdfSignatureError("too_many_signatures")
            context = ValidationContext(trust_roots=[], allow_fetching=False)
            reports = []
            for signature in signatures:
                try:
                    status = validate_pdf_signature(signature, context)
                except Exception:
                    reports.append(
                        {
                            "field_name": str(signature.field_name)[:256],
                            "signer": None,
                            "integrity": "unknown",
                            "coverage": "unknown",
                            "changes_since_signature": "unknown",
                            "docmdp_status": _docmdp_status(signature, None),
                            "trust": "not_evaluated",
                            "certificate_validity": "not_evaluated",
                        }
                    )
                    continue
                reports.append(_status_report(signature, status))
    except PdfSignatureError:
        raise
    except Exception:
        raise PdfSignatureError("signature_pdf_invalid") from None

    return {
        "version": 1,
        "signature_count": len(reports),
        "signatures": reports,
        "trust": "not_evaluated",
    }


def _write_report(report: dict[str, Any], report_path: Path) -> None:
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n"
    )


def sign_pdf_with_certificate(
    pdf_path: Path,
    certificate_path: Path,
    destination: Path,
    report_path: Path,
    passphrase: str | None,
    language: str = "en",
) -> None:
    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers
    from pyhanko.sign.general import SigningError

    try:
        certificate_size = certificate_path.stat().st_size
        if certificate_size < 1 or certificate_size > MAX_PKCS12_BYTES:
            raise PdfSignatureError("certificate_too_large")
        signer, certificate = _load_signer(certificate_path.read_bytes(), passphrase)
        signature_field = f"ILOCertSignature-{uuid.uuid4().hex}"
        with pdf_path.open("rb") as source, destination.open("xb") as output:
            writer = IncrementalPdfFileWriter(source)
            try:
                signers.sign_pdf(
                    writer,
                    signers.PdfSignatureMetadata(field_name=signature_field),
                    signer=signer,
                    output=output,
                )
            except SigningError as exc:
                if "forbids all changes" in str(exc).casefold():
                    raise PdfSignatureError("signature_docmdp_rejected") from None
                raise
        report = _signature_report(destination)
        signed_signature = next(
            (item for item in report["signatures"] if item["field_name"] == signature_field),
            None,
        )
        if (
            signed_signature is None
            or signed_signature["integrity"] != "intact"
            or signed_signature["coverage"] != "entire_file"
            or signed_signature["changes_since_signature"] != "none_detected"
        ):
            raise PdfSignatureError("signature_validation_failed")
        previous_signatures = [
            item for item in report["signatures"] if item["field_name"] != signature_field
        ]
        if any(item["docmdp_status"] == "rejected" for item in previous_signatures):
            raise PdfSignatureError("signature_docmdp_rejected")
        if any(item["docmdp_status"] == "unknown" for item in previous_signatures):
            raise PdfSignatureError("signature_docmdp_undetermined")
        signed_signature["certificate_validity"] = "valid_at_processing_time"
        report["signing_certificate_subject"] = certificate.subject.rfc4514_string()[:512]
        _add_report_notes(report, language)
        _write_report(report, report_path)
    except PdfSignatureError:
        destination.unlink(missing_ok=True)
        report_path.unlink(missing_ok=True)
        raise
    except Exception:
        destination.unlink(missing_ok=True)
        report_path.unlink(missing_ok=True)
        raise PdfSignatureError("signature_processing_failed") from None


def verify_pdf_signatures(pdf_path: Path, report_path: Path, language: str = "en") -> None:
    try:
        report = _signature_report(pdf_path)
        if not report["signature_count"]:
            report["summary"] = "no_signatures"
        _add_report_notes(report, language)
        _write_report(report, report_path)
    except PdfSignatureError:
        report_path.unlink(missing_ok=True)
        raise
    except Exception:
        report_path.unlink(missing_ok=True)
        raise PdfSignatureError("signature_processing_failed") from None


def _add_report_notes(report: dict[str, Any], language: str) -> None:
    if language == "pt-BR":
        report["trust_note"] = "A confiança do certificado e a revogação não foram avaliadas."
        report["analysis_note"] = (
            "A análise informa somente alterações detectáveis e avalia políticas de "
            "certificação com regras locais."
        )
    else:
        report["trust_note"] = "Certificate trust and revocation were not evaluated."
        report["analysis_note"] = (
            "Modification analysis reports detectable changes and evaluates certification "
            "policies using local rules."
        )


@contextmanager
def _quiet_pyhanko_logs():
    """Keep untrusted certificate strings and expected trust failures out of logs."""
    loggers = [logging.getLogger(name) for name in ("pyhanko", "pyhanko_certvalidator")]
    original_levels = [item.level for item in loggers]
    try:
        for item in loggers:
            item.setLevel(logging.CRITICAL)
        yield
    finally:
        for item, level in zip(loggers, original_levels, strict=True):
            item.setLevel(level)
