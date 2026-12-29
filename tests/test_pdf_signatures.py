from __future__ import annotations

import json
import os
import stat
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pymupdf
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import NameOID, ObjectIdentifier
from fastapi.testclient import TestClient

from i_love_open_converter import http_runtime as main_module
from i_love_open_converter import pdf_signatures, pdf_text_edit
from i_love_open_converter.database import get_job
from i_love_open_converter.main import create_app
from i_love_open_converter.pdf_signatures import PdfSignatureError, _load_signer
from i_love_open_converter.worker import process_one_job

from .type_helpers import require_app

DOCUMENT_SIGNING_EKU = ObjectIdentifier("1.3.6.1.5.5.7.3.36")


def _certificate_bundle(
    *,
    password: str | None = "secret-passphrase",
    not_before: datetime | None = None,
    not_after: datetime | None = None,
    key_usage: bool = True,
    digital_signature: bool = True,
    content_commitment: bool = False,
    key_encipherment: bool = False,
    extended_key_usage: tuple[ObjectIdentifier, ...] | None = (DOCUMENT_SIGNING_EKU,),
    key_type: str = "rsa",
    key_size: int = 2048,
) -> bytes:
    if key_type == "rsa":
        private_key = rsa.generate_private_key(public_exponent=65537, key_size=key_size)
    else:
        private_key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    valid_before = not_before or (
        not_after - timedelta(days=1)
        if not_after is not None and not_after <= now
        else now - timedelta(days=1)
    )
    subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Local Test Signer")])
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(private_key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(valid_before)
        .not_valid_after(not_after or now + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
    )
    if key_usage:
        builder = builder.add_extension(
            x509.KeyUsage(
                digital_signature=digital_signature,
                content_commitment=content_commitment,
                key_encipherment=key_encipherment,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
    if extended_key_usage is not None:
        builder = builder.add_extension(x509.ExtendedKeyUsage(extended_key_usage), critical=False)
    certificate = builder.sign(
        private_key,
        hashes.SHA256(),
    )
    encryption = (
        serialization.BestAvailableEncryption(password.encode("utf-8"))
        if password
        else serialization.NoEncryption()
    )
    return pkcs12.serialize_key_and_certificates(
        b"local test signer", private_key, certificate, None, encryption
    )


def _pdf_bytes() -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((40, 50), "Document to sign")
    content = document.tobytes()
    document.close()
    return content


def _certified_pdf(bundle: bytes, permission) -> bytes:
    from io import BytesIO

    from pyhanko.pdf_utils.incremental_writer import IncrementalPdfFileWriter
    from pyhanko.sign import signers

    signer, _ = _load_signer(bundle, "secret-passphrase")
    source = BytesIO(_pdf_bytes())
    output = BytesIO()
    writer = IncrementalPdfFileWriter(source)
    signers.sign_pdf(
        writer,
        signers.PdfSignatureMetadata(
            field_name="certification",
            certify=True,
            docmdp_permissions=permission,
        ),
        signer=signer,
        output=output,
    )
    return output.getvalue()


def test_signature_report_rejects_invalid_cms_with_intact_document_digest(tmp_path):
    from io import BytesIO

    from asn1crypto import cms
    from pyhanko.pdf_utils import generic
    from pyhanko.pdf_utils.reader import PdfFileReader
    from pyhanko.sign.fields import MDPPerm

    signed_pdf = _certified_pdf(_certificate_bundle(), MDPPerm.NO_CHANGES)
    signature = PdfFileReader(BytesIO(signed_pdf)).embedded_signatures[0]
    contents = signature.sig_object.raw_get(
        "/Contents", decrypt=generic.EncryptedObjAccess.RAW
    ).original_bytes
    content_info = cms.ContentInfo.load(contents)
    signer_info = content_info["content"]["signer_infos"][0]
    signature_value = signer_info["signature"].native
    signer_info["signature"] = signature_value[:-1] + bytes([signature_value[-1] ^ 1])
    modified_contents = content_info.dump()

    byte_range = [int(value) for value in signature.byte_range]
    hole_start, hole_end = byte_range[1], byte_range[2]
    original_hole = signed_pdf[hole_start:hole_end]
    assert bytes.fromhex(original_hole[1:-1].decode("ascii")) == contents
    assert len(modified_contents) <= len(contents)
    padded_contents = modified_contents + bytes(len(contents) - len(modified_contents))
    replacement = b"<" + padded_contents.hex().encode("ascii") + b">"
    assert len(replacement) == len(original_hole)
    tampered_pdf = signed_pdf[:hole_start] + replacement + signed_pdf[hole_end:]
    pdf_path = tmp_path / "tampered-cms.pdf"
    pdf_path.write_bytes(tampered_pdf)

    from pyhanko.sign.validation import validate_pdf_signature
    from pyhanko_certvalidator import ValidationContext

    with pdf_path.open("rb") as source:
        reader = PdfFileReader(source)
        status = validate_pdf_signature(
            reader.embedded_signatures[0],
            ValidationContext(trust_roots=[], allow_fetching=False),
        )

    assert status.intact is True
    assert status.valid is False
    report = pdf_signatures._signature_report(pdf_path)

    assert report["signature_count"] == 1
    assert report["signatures"][0]["integrity"] == "invalid"


def _certificate_upload(bundle: bytes):
    return [
        ("files", ("document.pdf", _pdf_bytes(), "application/pdf")),
        ("files", ("signer.p12", bundle, "application/x-pkcs12")),
    ]


@pytest.mark.parametrize("key_type", ["rsa", "ecdsa"])
def test_certificate_signature_and_verification_job_flow(settings, caplog, key_type):
    passphrase = "secret-passphrase"
    bundle = _certificate_bundle(password=passphrase, key_type=key_type)
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.sign_certificate", "password": passphrase},
            files=_certificate_upload(bundle),
        )
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        stored_job = get_job(settings.database_path, job_id)
        assert stored_job is not None
        assert stored_job["options"] == {"language": "pt-BR"}
        assert passphrase not in json.dumps(stored_job)
        certificate_path = settings.jobs_dir / job_id / "input" / "1_signer.p12"
        assert certificate_path.is_file()
        if os.name != "nt":
            assert stat.S_IMODE(certificate_path.stat().st_mode) & 0o077 == 0
        assert process_one_job(settings)

        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "succeeded"
        assert status["signature_report_url"] == f"/api/jobs/{job_id}/signature-report"
        signed_pdf = client.get(status["download_url"])
        report_response = client.get(status["signature_report_url"])
        assert signed_pdf.status_code == report_response.status_code == 200
        report = report_response.json()
        assert report_response.headers["cache-control"] == "no-store"
        assert report["signature_count"] == 1
        assert report["signatures"][0]["integrity"] == "intact"
        assert report["signatures"][0]["coverage"] == "entire_file"
        assert report["signatures"][0]["changes_since_signature"] == "none_detected"
        assert report["signatures"][0]["docmdp_status"] == "not_applicable"
        assert report["signatures"][0]["trust"] == "not_evaluated"
        assert "não foram avaliadas" in report["trust_note"]
        assert report["signatures"][0]["certificate_validity"] == "valid_at_processing_time"
        assert not (settings.jobs_dir / job_id / "input" / "1_signer.p12").exists()
        assert job_id not in require_app(client).state.credential_broker._entries
        assert passphrase not in caplog.text

        second_signature = client.post(
            "/api/jobs",
            data={"operation": "pdf.sign_certificate", "password": passphrase},
            files=[
                ("files", ("signed.pdf", signed_pdf.content, "application/pdf")),
                ("files", ("signer.p12", bundle, "application/x-pkcs12")),
            ],
        )
        assert second_signature.status_code == 202, second_signature.text
        assert process_one_job(settings)
        second_status = client.get(second_signature.json()["status_url"]).json()
        second_report = client.get(second_status["signature_report_url"]).json()
        assert second_status["state"] == "succeeded"
        assert second_report["signature_count"] == 2
        assert all(item["integrity"] == "intact" for item in second_report["signatures"])
        assert any(item["coverage"] == "signed_revision" for item in second_report["signatures"])
        assert any(item["coverage"] == "entire_file" for item in second_report["signatures"])

        verified = client.post(
            "/api/jobs",
            data={"operation": "pdf.verify_signature", "options": '{"language":"en"}'},
            files=[("files", ("signed.pdf", signed_pdf.content, "application/pdf"))],
        )
        assert verified.status_code == 202, verified.text
        assert process_one_job(settings)
        verification_status = client.get(verified.json()["status_url"]).json()
        assert verification_status["state"] == "succeeded"
        assert verification_status["files"][0]["name"] == "signature-report.json"
        downloaded_report = client.get(verification_status["download_url"])
        assert downloaded_report.status_code == 200
        assert downloaded_report.json()["signatures"][0]["integrity"] == "intact"

        modified_path = settings.data_dir / "modified-signed.pdf"
        modified_path.write_bytes(signed_pdf.content)
        document = pymupdf.open(modified_path)
        document[0].insert_text((40, 90), "Later revision")
        document.saveIncr()
        document.close()
        modified = client.post(
            "/api/jobs",
            data={"operation": "pdf.verify_signature"},
            files=[("files", ("modified.pdf", modified_path.read_bytes(), "application/pdf"))],
        )
        assert modified.status_code == 202, modified.text
        assert process_one_job(settings)
        modified_status = client.get(modified.json()["status_url"]).json()
        modified_report = client.get(modified_status["signature_report_url"]).json()
        assert modified_status["state"] == "succeeded"
        assert modified_report["signatures"][0]["coverage"] == "signed_revision"
        assert modified_report["signatures"][0]["changes_since_signature"] == "detected"


def test_certificate_signed_pdf_text_inspection_explains_signature(settings):
    passphrase = "secret-passphrase"
    bundle = _certificate_bundle(password=passphrase)

    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.sign_certificate", "password": passphrase},
            files=_certificate_upload(bundle),
        )
        assert submitted.status_code == 202, submitted.text
        assert process_one_job(settings)

        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        signed_pdf = client.get(status["download_url"])
        assert signed_pdf.status_code == 200

        inspection = client.post(
            "/api/pdf/text-runs",
            data={"page": "1"},
            files={"files": ("signed.pdf", signed_pdf.content, "application/pdf")},
        )

    assert inspection.status_code == 200, inspection.json()
    result = inspection.json()
    assert result["reason"] == "signed_document"
    assert result["status"] == "unsupported"
    assert result["runs"]
    assert all(
        run["can_delete"] is False
        and run["can_replace"] is False
        and run["reason"] == "signed_document"
        for run in result["runs"]
    )


def test_text_edit_detects_embedded_signature_when_flags_and_widgets_are_missing(monkeypatch):
    from pyhanko.sign.fields import MDPPerm

    signed_pdf = _certified_pdf(_certificate_bundle(), MDPPerm.NO_CHANGES)
    document = pymupdf.open(stream=signed_pdf, filetype="pdf")
    signature_widgets = list(document[0].widgets() or ())
    assert signature_widgets and all(widget.rect.is_empty for widget in signature_widgets)
    monkeypatch.setattr(pdf_text_edit, "_document_signature_flags", lambda _: -1)

    assert pdf_text_edit.document_has_signature_fields(document) is True
    result = pdf_text_edit.inspect_pdf_text_page(document, 1)
    assert result["reason"] == "signed_document"
    assert all(not run["can_delete"] and not run["can_replace"] for run in result["runs"])
    document.close()


def test_certificate_signature_rejects_bad_password_and_removes_temporary_input(settings):
    bundle = _certificate_bundle(password="correct-password")
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.sign_certificate", "password": "incorrect-password"},
            files=_certificate_upload(bundle),
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()

    assert status["state"] == "failed"
    assert status["error"]["code"] == "certificate_password_or_invalid"
    assert "download_url" not in status
    assert not (settings.jobs_dir / job_id / "input" / "1_signer.p12").exists()
    assert not (settings.jobs_dir / job_id / "output").exists()


@pytest.mark.parametrize(
    ("bundle_options", "error_code"),
    [
        (
            {"not_after": datetime.now(UTC) - timedelta(days=1)},
            "certificate_expired",
        ),
        (
            {"not_before": datetime.now(UTC) + timedelta(days=1)},
            "certificate_not_yet_valid",
        ),
        (
            {"extended_key_usage": (ObjectIdentifier("1.3.6.1.5.5.7.3.3"),)},
            "certificate_extended_key_usage_invalid",
        ),
        (
            {"digital_signature": False, "key_encipherment": True},
            "certificate_key_usage_invalid",
        ),
        ({"key_size": 1024}, "certificate_algorithm_unsupported"),
    ],
)
def test_certificate_policy_rejects_invalid_signing_certificates(bundle_options, error_code):
    bundle = _certificate_bundle(**bundle_options)
    with pytest.raises(PdfSignatureError) as error:
        _load_signer(bundle, b"secret-passphrase".decode())
    assert error.value.code == error_code


def test_certificate_policy_allows_missing_usage_extensions_and_ecdsa():
    bundle = _certificate_bundle(
        password=None,
        key_usage=False,
        extended_key_usage=None,
        key_type="ecdsa",
    )
    signer, certificate = _load_signer(bundle, "")
    assert signer.signing_cert.serial_number == certificate.serial_number
    mixed_eku = _certificate_bundle(
        password=None,
        extended_key_usage=(DOCUMENT_SIGNING_EKU, ObjectIdentifier("1.3.6.1.5.5.7.3.1")),
    )
    _load_signer(mixed_eku, "")


@pytest.mark.parametrize(
    ("permission_name", "expected_state"),
    [("NO_CHANGES", "failed"), ("FILL_FORMS", "succeeded")],
)
def test_certificate_signing_respects_existing_docmdp_policy(
    settings, permission_name, expected_state
):
    from pyhanko.sign.fields import MDPPerm

    bundle = _certificate_bundle()
    certified = _certified_pdf(bundle, getattr(MDPPerm, permission_name))
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.sign_certificate", "password": "secret-passphrase"},
            files=[
                ("files", ("certified.pdf", certified, "application/pdf")),
                ("files", ("signer.p12", bundle, "application/x-pkcs12")),
            ],
        )
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == expected_state
        if expected_state == "failed":
            assert status["error"]["code"] == "signature_docmdp_rejected"
            assert "download_url" not in status
            assert not (settings.jobs_dir / job_id / "output").exists()
        else:
            report = client.get(status["signature_report_url"]).json()
            prior = next(
                item for item in report["signatures"] if item["field_name"] == "certification"
            )
            assert prior["docmdp_status"] == "allowed"
            assert prior["integrity"] == "intact"


def test_certificate_signing_fails_closed_when_docmdp_cannot_be_determined(tmp_path, monkeypatch):
    from pyhanko.sign.fields import MDPPerm

    bundle = _certificate_bundle()
    source = tmp_path / "certified.pdf"
    certificate = tmp_path / "signer.p12"
    destination = tmp_path / "signed.pdf"
    report_path = tmp_path / "report.json"
    source.write_bytes(_certified_pdf(bundle, MDPPerm.FILL_FORMS))
    certificate.write_bytes(bundle)
    real_signature_report = pdf_signatures._signature_report

    def undetermined_report(path):
        report = real_signature_report(path)
        report["signatures"][0]["docmdp_status"] = "unknown"
        return report

    monkeypatch.setattr(pdf_signatures, "_signature_report", undetermined_report)
    with pytest.raises(PdfSignatureError) as error:
        pdf_signatures.sign_pdf_with_certificate(
            source, certificate, destination, report_path, "secret-passphrase"
        )

    assert error.value.code == "signature_docmdp_undetermined"
    assert not destination.exists()
    assert not report_path.exists()


def test_certificate_signing_fails_closed_when_new_signature_is_invalid(tmp_path, monkeypatch):
    bundle = _certificate_bundle()
    source = tmp_path / "source.pdf"
    certificate = tmp_path / "signer.p12"
    destination = tmp_path / "signed.pdf"
    report_path = tmp_path / "report.json"
    source.write_bytes(_pdf_bytes())
    certificate.write_bytes(bundle)
    real_signature_report = pdf_signatures._signature_report

    def invalid_signature_report(path):
        report = real_signature_report(path)
        report["signatures"][0]["integrity"] = "invalid"
        return report

    monkeypatch.setattr(pdf_signatures, "_signature_report", invalid_signature_report)
    with pytest.raises(PdfSignatureError) as error:
        pdf_signatures.sign_pdf_with_certificate(
            source, certificate, destination, report_path, "secret-passphrase"
        )

    assert error.value.code == "signature_validation_failed"
    assert not destination.exists()
    assert not report_path.exists()


def test_certificate_report_endpoint_is_limited_to_completed_signature_jobs(settings):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.verify_signature"},
            files=[("files", ("document.pdf", _pdf_bytes(), "application/pdf"))],
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        assert client.get(f"/api/jobs/{job_id}/signature-report").status_code == 409
        assert client.get("/api/jobs/not-a-uuid/signature-report").status_code == 404
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "succeeded"
        report = client.get(status["signature_report_url"])
        assert report.status_code == 200
        assert report.headers["cache-control"] == "no-store"
        assert report.json()["signature_count"] == 0
        assert report.json()["summary"] == "no_signatures"
        if os.name != "nt":
            report_path = settings.jobs_dir / job_id / "output" / "signature-report.json"
            outside_path = settings.data_dir / "outside-report.json"
            outside_path.write_text('{"outside": true}', encoding="utf-8")
            report_path.unlink()
            report_path.symlink_to(outside_path)
            assert client.get(status["signature_report_url"]).status_code == 404
        unrelated = client.post(
            "/api/jobs",
            data={"operation": "pdf.summary"},
            files=[("files", ("document.pdf", _pdf_bytes(), "application/pdf"))],
        )
        assert unrelated.status_code == 202
        unrelated_report = client.get(f"/api/jobs/{unrelated.json()['job_id']}/signature-report")
        assert unrelated_report.status_code == 404


def test_signature_tool_routes_keep_visual_signing_separate(settings):
    with TestClient(create_app(settings)) as client:
        visual = client.get("/tools/pdf-sign")
        digital = client.get("/tools/pdf-sign-certificate")
        verify = client.get("/tools/pdf-verify-signature")

    assert visual.status_code == digital.status_code == verify.status_code == 200
    assert "does not use a digital certificate" in visual.text
    assert 'data-mode="sign"' in digital.text
    assert 'data-mode="verify"' in verify.text


def test_certificate_upload_acl_removes_inheritance_and_grants_only_service_and_system(
    tmp_path, monkeypatch
):
    commands = []

    def run(command, **kwargs):
        commands.append((command, kwargs))
        if "whoami.exe" in command[0]:
            return SimpleNamespace(stdout='"TEST\\worker","S-1-5-21-100-200-300-1001"')
        return SimpleNamespace(stdout="processed")

    monkeypatch.setattr(main_module.subprocess, "run", run)
    certificate_path = tmp_path / "signer.p12"
    certificate_path.write_bytes(b"")
    main_module._restrict_certificate_file_acl(certificate_path)

    assert len(commands) == 2
    acl_command = commands[1][0]
    assert "/inheritance:r" in acl_command
    assert "*S-1-5-21-100-200-300-1001:(F)" in acl_command
    assert "*S-1-5-18:(F)" in acl_command
    assert commands[1][1]["check"] is True
