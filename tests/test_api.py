from __future__ import annotations

import base64
import json
import sqlite3
import time
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from io import BytesIO
from zipfile import ZipFile

import pymupdf
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from i_love_open_converter import pdf_constants
from i_love_open_converter.database import (
    claim_next_job,
    get_job,
    record_worker_heartbeat,
)
from i_love_open_converter.main import create_app
from i_love_open_converter.secret_broker import CredentialBrokerError
from i_love_open_converter.worker import (
    cleanup_expired_jobs,
    process_one_job,
    recover_interrupted_jobs,
)

from .type_helpers import (
    frame_count,
    gray_extrema,
    quantization,
    read_pixel,
    require_app,
    require_job,
)


def _multipart(filename: str, content: bytes, content_type: str = "image/jpeg"):
    return {"files": (filename, content, content_type)}


def _encrypted_pdf(text: str, password: str) -> bytes:
    document = pymupdf.open()
    document.new_page().insert_text((20, 40), text)
    source = document.tobytes(
        encryption=pdf_constants.PDF_ENCRYPT_AES_256,
        owner_pw=f"owner-{password}",
        user_pw=password,
    )
    document.close()
    return source


def _image_rect_on_page(page):
    images = page.get_images(full=True)
    assert images
    rectangles = page.get_image_rects(images[0][0])
    assert len(rectangles) == 1
    return rectangles[0]


def test_extract_images_deduplicates_and_preserves_transparency(settings, pdf_bytes):
    image = BytesIO()
    Image.new("RGBA", (8, 8), (255, 0, 0, 80)).save(image, format="PNG")
    document = pymupdf.open()
    page = document.new_page()
    xref = page.insert_image(pymupdf.Rect(10, 10, 100, 100), stream=image.getvalue())
    document.new_page().insert_image(pymupdf.Rect(10, 10, 100, 100), xref=xref)
    source = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.extract_images"},
            files=_multipart("a.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(submitted.json()["status_url"] + "/download")
        assert result.status_code == 200
        with ZipFile(BytesIO(result.content)) as archive:
            assert archive.namelist() == ["image-001.png"]
            with Image.open(BytesIO(archive.read("image-001.png"))) as extracted:
                assert extracted.convert("RGBA").getpixel((0, 0)) == (255, 0, 0, 80)
        empty = client.post(
            "/api/jobs",
            data={"operation": "pdf.extract_images"},
            files=_multipart("empty.pdf", pdf_bytes, "application/pdf"),
        )
        assert empty.status_code == 202
        assert process_one_job(settings)
        status = client.get(empty.json()["status_url"]).json()
        assert status["state"] == "failed" and status["error"]["code"] == "no_images"


def test_extracts_image_in_annotation_appearance(settings):
    image = BytesIO()
    Image.new("RGB", (4, 4), "red").save(image, "PNG")
    document = pymupdf.open()
    page = document.new_page()
    image_xref = page.insert_image(pymupdf.Rect(10, 10, 50, 50), stream=image.getvalue())
    content = page.get_contents()[0]
    annotation = page.add_stamp_annot(pymupdf.Rect(20, 20, 120, 120))
    appearance = int(document.xref_get_key(annotation.xref, "AP/N")[1].split()[0])
    document.update_object(
        appearance,
        f"<< /Type /XObject /Subtype /Form /BBox [0 0 100 100] "
        f"/Resources << /XObject << /Im {image_xref} 0 R >> >> >>",
    )
    document.update_stream(appearance, b"q 100 0 0 100 0 0 cm /Im Do Q")
    document.update_stream(content, b"")
    source = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.extract_images"},
            files=_multipart("annotation.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(submitted.json()["status_url"] + "/download")
        assert result.status_code == 200
        with ZipFile(BytesIO(result.content)) as archive:
            with Image.open(BytesIO(archive.read("image-001.png"))) as extracted:
                assert extracted.convert("RGB").getpixel((0, 0)) == (255, 0, 0)


def test_extracts_inline_pdf_image(settings):
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((20, 50), "placeholder")
    xref = page.get_contents()[0]
    document.update_stream(
        xref,
        b"q 10 0 0 10 10 10 cm BI /W 1 /H 1 /CS /RGB /BPC 8 ID " + bytes([255, 0, 0]) + b" EI Q",
    )
    source = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.extract_images"},
            files=_multipart("a.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(submitted.json()["status_url"] + "/download")
        assert result.status_code == 200
        with ZipFile(BytesIO(result.content)) as archive:
            assert archive.namelist() == ["image-001.png"]
            with Image.open(BytesIO(archive.read("image-001.png"))) as extracted:
                assert extracted.convert("RGB").getpixel((0, 0)) == (255, 0, 0)


def test_extracts_distinct_pdf_objects_even_when_pixels_are_identical(settings):
    image = BytesIO()
    Image.new("RGB", (4, 4), "red").save(image, "PNG")
    document = pymupdf.open()
    page = document.new_page()
    first = page.insert_image(pymupdf.Rect(0, 0, 20, 20), stream=image.getvalue())
    second = document.get_new_xref()
    document.update_object(second, document.xref_object(first))
    document.update_stream(second, document.xref_stream(first))
    page.insert_image(pymupdf.Rect(30, 0, 50, 20), xref=second)
    source = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.extract_images"},
            files=_multipart("a.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(submitted.json()["status_url"] + "/download")
        with ZipFile(BytesIO(result.content)) as archive:
            assert archive.namelist() == ["image-001.png", "image-002.png"]


def test_extraction_follows_drawing_order_with_reuse_and_inline_images(settings):
    image = BytesIO()
    Image.new("RGB", (4, 4), "red").save(image, "PNG")
    document = pymupdf.open()
    page = document.new_page()
    first = page.insert_image(pymupdf.Rect(0, 0, 20, 20), stream=image.getvalue())
    page.insert_image(pymupdf.Rect(30, 0, 50, 20), xref=first)
    second = document.get_new_xref()
    document.update_object(second, document.xref_object(first))
    document.update_stream(second, document.xref_stream(first))
    page.insert_image(pymupdf.Rect(90, 0, 110, 20), xref=second)
    streams = page.get_contents()
    inline = (
        b"q 10 0 0 10 60 10 cm BI /W 1 /H 1 /CS /RGB /BPC 8 ID " + bytes([0, 255, 0]) + b" EI Q\n"
    )
    combined = (
        document.xref_stream(streams[0])
        + document.xref_stream(streams[1])
        + inline
        + document.xref_stream(streams[2])
    )
    document.update_stream(streams[0], combined)
    page.set_contents(streams[0])
    source = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.extract_images"},
            files=_multipart("a.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(submitted.json()["status_url"] + "/download")
        assert result.status_code == 200
        with ZipFile(BytesIO(result.content)) as archive:
            assert archive.namelist() == ["image-001.png", "image-002.png", "image-003.png"]
            colors = []
            for name in archive.namelist():
                with Image.open(BytesIO(archive.read(name))) as extracted:
                    colors.append(extracted.convert("RGB").getpixel((0, 0)))
            assert colors == [(255, 0, 0), (0, 255, 0), (255, 0, 0)]


def test_extracts_images_inside_nested_pdf_forms(settings):
    image = BytesIO()
    Image.new("RGB", (4, 4), "blue").save(image, "PNG")
    child = pymupdf.open()
    child.new_page(width=100, height=100).insert_image(
        pymupdf.Rect(0, 0, 50, 50), stream=image.getvalue()
    )
    parent = pymupdf.open()
    parent.new_page(width=200, height=200).show_pdf_page(pymupdf.Rect(0, 0, 100, 100), child, 0)
    source = parent.tobytes()
    parent.close()
    child.close()
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.extract_images"},
            files=_multipart("a.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(submitted.json()["status_url"] + "/download")
        assert result.status_code == 200
        with ZipFile(BytesIO(result.content)) as archive:
            with Image.open(BytesIO(archive.read("image-001.png"))) as extracted:
                assert extracted.convert("RGB").getpixel((0, 0)) == (0, 0, 255)


def test_organization_inserts_pages_from_the_requested_source(settings):
    def make_pdf(prefix):
        document = pymupdf.open()
        for number in range(1, 4):
            document.new_page().insert_text((40, 50), f"{prefix} {number}")
        data = document.tobytes()
        document.close()
        return data

    files = [
        ("files", ("first.pdf", make_pdf("First"), "application/pdf")),
        ("files", ("second.pdf", make_pdf("Second"), "application/pdf")),
    ]
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.organize",
                "options": json.dumps({"pages": [[1, 1], [2, 2], [2, 3], [1, 2], [1, 3]]}),
            },
            files=files,
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        response = client.get(submitted.json()["status_url"] + "/download")
        with pymupdf.open(stream=response.content, filetype="pdf") as result:
            assert [page.get_text().strip() for page in result] == [
                "First 1",
                "Second 2",
                "Second 3",
                "First 2",
                "First 3",
            ]


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_edited_text_is_upright_on_rotated_pages(settings, rotation):
    document = pymupdf.open()
    page = document.new_page(width=300, height=200)
    page.set_rotation(rotation)
    source = document.tobytes()
    document.close()
    options = {
        "kind": "text",
        "page": 1,
        "rectangle": [0.1, 0.1, 0.9, 0.9],
        "color": "#000000",
        "font": "helv",
        "font_size": 12,
        "text": "São Paulo — café €",
    }
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.edit", "options": json.dumps(options)},
            files=_multipart("a.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        response = client.get(submitted.json()["status_url"] + "/download")
        assert response.status_code == 200
        with pymupdf.open(stream=response.content, filetype="pdf") as result:
            page = result[0]
            line = page.get_text("dict")["blocks"][0]["lines"][0]
            assert line["spans"][0]["text"] == options["text"]
            vector = (
                pymupdf.Point(*line["dir"]) * page.rotation_matrix
                - pymupdf.Point(0, 0) * page.rotation_matrix
            )
            assert vector.x == pytest.approx(1)
            assert vector.y == pytest.approx(0)


def test_pdf_edit_preserves_unicode_and_rejects_missing_glyphs(settings, pdf_bytes):
    options = {
        "kind": "text",
        "page": 1,
        "rectangle": [0.05, 0.05, 0.95, 0.95],
        "color": "#000000",
        "font": "helv",
        "font_size": 12,
        "text": "São Paulo — café €",
    }
    with TestClient(create_app(settings)) as client:
        result = client.post(
            "/api/jobs",
            data={"operation": "pdf.edit", "options": json.dumps(options)},
            files=_multipart("a.pdf", pdf_bytes, "application/pdf"),
        )
        assert result.status_code == 202
        assert process_one_job(settings)
        output = client.get(result.json()["status_url"] + "/download")
        with pymupdf.open(stream=output.content, filetype="pdf") as document:
            assert options["text"] in document[0].get_text()
        options["text"] = "\U0001f984"
        invalid = client.post(
            "/api/jobs",
            data={"operation": "pdf.edit", "options": json.dumps(options)},
            files=_multipart("a.pdf", pdf_bytes, "application/pdf"),
        )
        assert invalid.status_code == 422


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_signature_image_orientation_matches_preview_on_rotated_pages(settings, rotation):
    document = pymupdf.open()
    page = document.new_page(width=200, height=100)
    page.set_rotation(rotation)
    source = document.tobytes()
    document.close()
    signature = Image.new("RGB", (100, 100), "red")
    for x in range(50, 100):
        for y in range(100):
            signature.putpixel((x, y), (0, 0, 255))
    buffer = BytesIO()
    signature.save(buffer, "PNG")
    options = {"kind": "image", "page": 1, "rectangle": [0, 0, 1, 1], "color": "#000000"}
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.sign", "options": json.dumps(options)},
            files=[
                ("files", ("a.pdf", source, "application/pdf")),
                ("files", ("sign.png", buffer.getvalue(), "image/png")),
            ],
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        result = client.get(response.json()["status_url"] + "/download")
        with pymupdf.open(stream=result.content, filetype="pdf") as output:
            pixmap = output[0].get_pixmap(colorspace=pymupdf.csRGB, alpha=False)
            rendered = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            middle = pixmap.height // 2
            assert read_pixel(rendered, (pixmap.width // 2 - 20, middle))[0] > 200
            assert read_pixel(rendered, (pixmap.width // 2 + 20, middle))[2] > 200


def test_multiline_form_field_remains_unchanged_when_another_field_is_edited(settings):
    document = pymupdf.open()
    page = document.new_page()
    for name, value, flags, top in [
        ("notes", "line one\nline two", pdf_constants.PDF_TX_FIELD_IS_MULTILINE, 10),
        ("name", "old", 0, 100),
    ]:
        widget = pymupdf.Widget()
        widget.field_type = pdf_constants.PDF_WIDGET_TYPE_TEXT
        widget.field_name = name
        widget.field_flags = flags
        widget.field_value = value
        widget.rect = pymupdf.Rect(10, top, 250, top + 60)
        page.add_widget(widget)
    data = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        fields = client.post(
            "/api/pdf/fields", files=_multipart("a.pdf", data, "application/pdf")
        ).json()["fields"]
        by_name = {field["name"]: field for field in fields}
        assert by_name["notes"]["multiline"] is True
        assert by_name["notes"]["value"] == "line one\nline two"
        updates = [{"id": by_name["name"]["id"], "value": "new"}]
        job = client.post(
            "/api/jobs",
            data={"operation": "pdf.forms", "options": json.dumps({"updates": updates})},
            files=_multipart("a.pdf", data, "application/pdf"),
        )
        assert job.status_code == 202
        assert process_one_job(settings)
        output = client.get(job.json()["status_url"] + "/download")
        with pymupdf.open(stream=output.content, filetype="pdf") as result:
            values = {widget.field_name: widget.field_value for widget in result[0].widgets()}
            assert values["notes"] == "line one\nline two"
            assert values["name"] == "new"


def test_unlock_accepts_owner_password_when_open_password_is_empty(settings):
    document = pymupdf.open()
    document.new_page().insert_text((20, 40), "protected")
    source = document.tobytes(
        encryption=pdf_constants.PDF_ENCRYPT_AES_256, owner_pw="owner123", user_pw=""
    )
    document.close()
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.unlock", "password": "owner123"},
            files=_multipart("restricted.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(submitted.json()["status_url"] + "/download")
        assert result.status_code == 200
        with pymupdf.open(stream=result.content, filetype="pdf") as output:
            assert output.xref_get_key(-1, "Encrypt")[0] == "null"
            assert "protected" in output[0].get_text()


def test_redaction_fails_closed_for_accessibility_actualtext(settings):
    document = pymupdf.open()
    page = document.new_page(width=200, height=200)
    page.insert_text((20, 40), "visible text")
    content_xref = page.get_contents()[0]
    content = document.xref_stream(content_xref)
    document.update_stream(
        content_xref, b"/Span << /#41ctualText (SECRET_IN_ACTUALTEXT) >> BDC\n" + content + b"\nEMC"
    )
    source = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.redact",
                "options": json.dumps({"regions": [{"page": 1, "rectangle": [0, 0, 1, 1]}]}),
            },
            files=_multipart("a.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        assert client.get(submitted.json()["status_url"]).json()["state"] == "failed"
        assert client.get(submitted.json()["status_url"] + "/download").status_code == 409


def test_pdf_repair_recovers_cross_reference_and_handles_unreadable_file(settings, pdf_bytes):
    import re

    damaged = re.sub(rb"startxref\s+\d+", b"startxref\n0", pdf_bytes)
    with pymupdf.open(stream=damaged, filetype="pdf") as document:
        assert document.is_repaired
    with TestClient(create_app(settings)) as client:
        request = client.post(
            "/api/jobs",
            data={"operation": "pdf.repair"},
            files=_multipart("damaged.pdf", damaged, "application/pdf"),
        )
        assert request.status_code == 202
        assert process_one_job(settings)
        response = client.get(request.json()["status_url"] + "/download")
        assert response.status_code == 200
        with pymupdf.open(stream=response.content, filetype="pdf") as document:
            assert not document.is_repaired
            assert document[0].get_text().strip() == "Test page 1"
        invalid = client.post(
            "/api/jobs",
            data={"operation": "pdf.repair"},
            files=_multipart("bad.pdf", b"not a pdf", "application/pdf"),
        )
        assert invalid.status_code == 202
        assert process_one_job(settings)
        status = client.get(invalid.json()["status_url"]).json()
        assert status["state"] == "failed" and status["error"]["code"] == "invalid_file"


def test_pdf_compare_reports_changed_added_and_removed_pages(settings):
    def make_pdf(pages):
        document = pymupdf.open()
        for text in pages:
            page = document.new_page(width=200, height=100)
            page.insert_text((20, 50), text)
        data = document.tobytes()
        document.close()
        return data

    first, second = make_pdf(["A", "B", "C", "D"]), make_pdf(["A", "B changed", "C", "E", "F"])
    uploads = [
        ("files", ("before.pdf", first, "application/pdf")),
        ("files", ("after.pdf", second, "application/pdf")),
    ]
    with TestClient(create_app(settings)) as client:
        invalid = client.post(
            "/api/jobs",
            data={"operation": "pdf.compare"},
            files=_multipart("one.pdf", first, "application/pdf"),
        )
        assert invalid.status_code == 422
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.compare", "options": '{"language":"en"}'},
            files=uploads,
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        result = client.get(response.json()["status_url"] + "/download")
        assert result.status_code == 200
        assert "text/html" in result.headers["content-type"]
        assert "Unchanged: 2" in result.text
        assert "Changed: 2" in result.text
        assert "Added: 1" in result.text
        assert "Removed: 0" in result.text
        assert result.text.count('src="data:image/png;base64,') == 9


def test_pdf_compare_reports_removed_page(settings, pdf_bytes):
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        document.delete_page(1)
        shorter = document.tobytes()
    uploads = [
        ("files", ("before.pdf", pdf_bytes, "application/pdf")),
        ("files", ("after.pdf", shorter, "application/pdf")),
    ]
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.compare", "options": '{"language":"en"}'},
            files=uploads,
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        report = client.get(response.json()["status_url"] + "/download")
        assert "Unchanged: 1" in report.text
        assert "Removed: 1" in report.text
        assert "Added: 0" in report.text


def test_organize_pdf_pages_and_reject_invalid_selection(settings, pdf_bytes):
    with TestClient(create_app(settings)) as client:
        assert client.get("/tools/pdf-organize").status_code == 200
        inspected = client.post(
            "/api/pdf/pages", files=_multipart("a.pdf", pdf_bytes, "application/pdf")
        )
        assert inspected.json() == {"page_count": 2}
        uploads = [
            ("files", ("a.pdf", pdf_bytes, "application/pdf")),
            ("files", ("b.pdf", pdf_bytes, "application/pdf")),
        ]
        for pages in ([], [[1, 3]], [[3, 1]], [[1, 1], [1, 1]], [[True, 1]]):
            response = client.post(
                "/api/jobs",
                data={"operation": "pdf.organize", "options": json.dumps({"pages": pages})},
                files=uploads,
            )
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "invalid_options"
        response = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.organize",
                "options": json.dumps({"pages": [[1, 2], [2, 1], [1, 1]]}),
            },
            files=uploads,
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        download = client.get(response.json()["status_url"] + "/download")
        assert download.status_code == 200
        with pymupdf.open(stream=download.content, filetype="pdf") as document:
            assert [page.get_text().strip() for page in document] == [
                "Test page 2",
                "Test page 1",
                "Test page 1",
            ]


def test_pdf_page_inspection_rejects_non_pdf_content(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        inspected = client.post(
            "/api/pdf/pages", files=_multipart("fake.pdf", jpeg_bytes, "application/pdf")
        )
        assert inspected.status_code == 422
        assert inspected.json()["error"]["code"] == "invalid_file"
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.organize", "options": '{"pages": [[1, 1]]}'},
            files=_multipart("fake.pdf", jpeg_bytes, "application/pdf"),
        )
        assert submitted.status_code == 422
        assert submitted.json()["error"]["code"] == "invalid_file"


def test_pdf_page_inspection_preserves_passwords_and_no_store_response(settings):
    password = "organize-page-count-password"
    protected = _encrypted_pdf("Protected page", password)
    uploads = _multipart("protected.pdf", protected, "application/pdf")

    with TestClient(create_app(settings)) as client:
        missing = client.post("/api/pdf/pages", files=uploads)
        invalid = client.post("/api/pdf/pages", data={"password": "wrong-password"}, files=uploads)
        accepted = client.post("/api/pdf/pages", data={"password": password}, files=uploads)
        detected = client.post(
            "/api/pdf/pages",
            data={"password": password, "include_text_detection": "true"},
            files=uploads,
        )

    assert missing.status_code == 422
    assert missing.json()["error"]["code"] == "pdf_password_required"
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "pdf_password_invalid"
    assert accepted.status_code == 200
    assert accepted.json() == {"page_count": 1}
    assert accepted.headers["cache-control"] == "no-store"
    assert detected.status_code == 200
    assert detected.json() == {"page_count": 1, "has_selectable_text": None}
    assert detected.headers["cache-control"] == "no-store"


def test_pdf_page_text_detection_is_opt_in_and_returns_no_document_text(
    settings, pdf_bytes, jpeg_bytes
):
    document = pymupdf.open()
    document.new_page().insert_image(pymupdf.Rect(0, 0, 100, 100), stream=jpeg_bytes)
    scanned_pdf = document.tobytes()
    document.close()

    with TestClient(create_app(settings)) as client:
        ordinary = client.post(
            "/api/pdf/pages", files=_multipart("text.pdf", pdf_bytes, "application/pdf")
        )
        detected_text = client.post(
            "/api/pdf/pages",
            data={"include_text_detection": "true"},
            files=_multipart("text.pdf", pdf_bytes, "application/pdf"),
        )
        detected_scan = client.post(
            "/api/pdf/pages",
            data={"include_text_detection": "true"},
            files=_multipart("scan.pdf", scanned_pdf, "application/pdf"),
        )

    assert ordinary.json() == {"page_count": 2}
    assert detected_text.json() == {"page_count": 2, "has_selectable_text": True}
    assert detected_scan.json() == {"page_count": 1, "has_selectable_text": False}


def test_pdf_page_text_detection_returns_unknown_when_inspection_is_busy(
    settings, pdf_bytes, monkeypatch
):
    from i_love_open_converter import http_runtime as main_module

    class BusySemaphore:
        def acquire(self, blocking=False):
            return False

        def release(self):
            raise AssertionError("a slot that was not acquired must not be released")

    monkeypatch.setattr(main_module, "_PDF_TEXT_INSPECTION_SLOTS", BusySemaphore())
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/pdf/pages",
            data={"include_text_detection": "true"},
            files=_multipart("text.pdf", pdf_bytes, "application/pdf"),
        )

    assert response.json() == {"page_count": 2, "has_selectable_text": None}


def test_pdf_page_text_detection_is_bounded_by_ocr_page_limit(settings):
    from i_love_open_converter.ocr_ops import MAX_OCR_PAGES

    document = pymupdf.open()
    for _ in range(MAX_OCR_PAGES):
        document.new_page()
    document.new_page().insert_text((20, 40), "Text after the inspection budget")
    source = document.tobytes()
    document.close()

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/pdf/pages",
            data={"include_text_detection": "true"},
            files=_multipart("long.pdf", source, "application/pdf"),
        )

    assert response.status_code == 200
    assert response.json() == {
        "page_count": MAX_OCR_PAGES + 1,
        "has_selectable_text": None,
    }


def test_pdf_page_text_detection_rejects_invalid_option(settings, pdf_bytes):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/pdf/pages",
            data={"include_text_detection": "yes"},
            files=_multipart("text.pdf", pdf_bytes, "application/pdf"),
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"


def test_pdf_preview_renders_selected_page_and_rejects_invalid_input(
    settings, pdf_bytes, jpeg_bytes
):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/pdf/preview",
            data={"page": "2"},
            files=_multipart("document.pdf", pdf_bytes, "application/pdf"),
        )
        assert response.status_code == 200
        assert response.headers["content-type"] == "image/png"
        with Image.open(BytesIO(response.content)) as preview:
            assert preview.size == (240, 120)
        for number in ("0", "3", "-1", "1.5"):
            result = client.post(
                "/api/pdf/preview",
                data={"page": number},
                files=_multipart("document.pdf", pdf_bytes, "application/pdf"),
            )
            assert result.status_code == 422
        invalid = client.post(
            "/api/pdf/preview", files=_multipart("fake.pdf", jpeg_bytes, "application/pdf")
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_file"


def test_crop_preserves_unselected_pages_and_respects_rotation(settings):
    source = pymupdf.open()
    page = source.new_page(width=300, height=200)
    page.insert_text((70, 70), "inside")
    page.set_cropbox(pymupdf.Rect(20, 10, 280, 190))
    page.set_rotation(90)
    source.new_page(width=300, height=200)
    pdf = source.tobytes()
    source.close()
    with TestClient(create_app(settings)) as client:
        for rectangle, ranges in [
            ([0, 0, 0, 1], "1"),
            ([0, 0, 2, 1], "1"),
            ([0, 0, 1, True], "1"),
            ([0, 0, 1, 1], "3"),
        ]:
            result = client.post(
                "/api/jobs",
                data={
                    "operation": "pdf.crop",
                    "options": json.dumps({"rectangle": rectangle, "ranges": ranges}),
                },
                files=_multipart("a.pdf", pdf, "application/pdf"),
            )
            assert result.status_code == 422
            assert result.json()["error"]["code"] == "invalid_options"
        result = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.crop",
                "options": json.dumps({"rectangle": [0, 0, 0.5, 1], "ranges": "1"}),
            },
            files=_multipart("a.pdf", pdf, "application/pdf"),
        )
        assert result.status_code == 202
        assert process_one_job(settings)
        response = client.get(result.json()["status_url"] + "/download")
        assert response.status_code == 200
        with pymupdf.open(stream=response.content, filetype="pdf") as document:
            assert document[0].rotation == 90
            assert document[0].rect.width == pytest.approx(90)
            assert document[0].rect.height == pytest.approx(260)
            assert document[0].cropbox == pymupdf.Rect(20, 100, 280, 190)
            assert document[1].rect == pymupdf.Rect(0, 0, 300, 200)


def test_pdf_preview_limits_large_page_dimensions(settings):
    document = pymupdf.open()
    document.new_page(width=3000, height=1500)
    source = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/pdf/preview", files=_multipart("large.pdf", source, "application/pdf")
        )
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        with Image.open(BytesIO(response.content)) as preview:
            assert preview.size == (1000, 500)


@pytest.mark.parametrize("kind", ["text", "image", "shape", "note"])
def test_pdf_edit_adds_requested_content(settings, pdf_bytes, jpeg_bytes, kind):
    options = {
        "kind": kind,
        "page": 1,
        "rectangle": [0.1, 0.1, 0.9, 0.9],
        "color": "#ff0000",
        "font": "helv",
        "font_size": 12,
        "text": "Example note",
        "shape": "ellipse",
    }
    uploads = [("files", ("a.pdf", pdf_bytes, "application/pdf"))]
    if kind == "image":
        uploads.append(("files", ("photo.jpg", jpeg_bytes, "image/jpeg")))
    with TestClient(create_app(settings)) as client:
        invalid = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.edit",
                "options": json.dumps({**options, "rectangle": [0, 0, 2, 1]}),
            },
            files=uploads,
        )
        assert invalid.status_code == 422
        result = client.post(
            "/api/jobs",
            data={"operation": "pdf.edit", "options": json.dumps(options)},
            files=uploads,
        )
        assert result.status_code == 202
        assert process_one_job(settings)
        response = client.get(result.json()["status_url"] + "/download")
        assert response.status_code == 200
        with pymupdf.open(stream=response.content, filetype="pdf") as document:
            page = document[0]
            if kind == "text":
                assert "Example note" in page.get_text()
            elif kind == "image":
                assert len(page.get_images()) == 1
            elif kind == "shape":
                assert len(page.get_drawings()) == 1
            else:
                assert list(page.annots())[0].info["content"] == "Example note"


def test_existing_pdf_text_can_be_replaced_removed_and_previewed(settings):
    source_document = pymupdf.open()
    for page_number in (1, 2):
        page = source_document.new_page(width=320, height=220)
        page.insert_text((40, 70), f"Replace {page_number}", fontname="helv", fontsize=12)
        page.insert_text((40, 120), "Keep this line", fontname="helv", fontsize=12)
    source = source_document.tobytes()
    source_document.close()

    with TestClient(create_app(settings)) as client:
        inspected = client.post(
            "/api/pdf/text-runs",
            data={"page": "1"},
            files=_multipart("source.pdf", source, "application/pdf"),
        )
        assert inspected.status_code == 200
        assert inspected.headers["cache-control"] == "no-store"
        inspection = inspected.json()
        assert inspection["status"] == "editable"
        assert inspection["page_count"] == 2
        assert inspection["runs"][0]["text"] == "Replace 1"
        assert inspection["runs"][0]["can_replace"] is True
        with Image.open(BytesIO(base64.b64decode(inspection["preview"]))) as preview:
            assert preview.size[0] > 0 and preview.size[1] > 0

        invalid = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.edit_text",
                "options": json.dumps(
                    {
                        "changes": [
                            {
                                "page": 1,
                                "run_index": 0,
                                "text": "Changed",
                                "rectangle": [0, 0, 1, 1],
                            }
                        ]
                    }
                ),
            },
            files=_multipart("source.pdf", source, "application/pdf"),
        )
        assert invalid.status_code == 422

        submitted = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.edit_text",
                "options": json.dumps(
                    {
                        "language": "en",
                        "changes": [
                            {"page": 1, "run_index": 0, "text": "Changed"},
                            {"page": 2, "run_index": 0, "text": ""},
                        ],
                    }
                ),
            },
            files=_multipart("source.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202, submitted.text
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "succeeded", status

        for page_number in (1, 2):
            preview = client.get(
                f"/api/jobs/{submitted.json()['job_id']}/preview?page={page_number}"
            )
            assert preview.status_code == 200
            assert preview.headers["content-type"] == "image/png"
            assert preview.headers["cache-control"] == "no-store"
        assert (
            client.get(f"/api/jobs/{submitted.json()['job_id']}/preview?page=3").status_code == 422
        )

        download = client.get(status["download_url"])
        assert download.status_code == 200
        with pymupdf.open(stream=download.content, filetype="pdf") as result:
            assert "Changed" in result[0].get_text()
            assert "Replace 1" not in result[0].get_text()
            assert "Keep this line" in result[0].get_text()
            assert "Replace 2" not in result[1].get_text()
            assert "Keep this line" in result[1].get_text()
            streams = [
                result.xref_stream(xref)
                for xref in range(1, result.xref_length())
                if result.xref_is_stream(xref)
            ]
            assert all(
                b"Replace 1" not in stream and b"Replace 2" not in stream for stream in streams
            )

        other_job = client.post(
            "/api/jobs",
            data={"operation": "pdf.edit", "options": json.dumps({"kind": "text"})},
            files=_multipart("source.pdf", source, "application/pdf"),
        )
        assert other_job.status_code == 422
        assert client.get("/api/jobs/not-a-uuid/preview?page=1").status_code == 404


def test_pdf_text_run_inspection_explains_password_and_scanned_inputs(settings):
    scanned = pymupdf.open()
    scanned.new_page(width=120, height=120)
    scanned_pdf = scanned.tobytes()
    scanned.close()
    protected = _encrypted_pdf("Protected", "secret")

    with TestClient(create_app(settings)) as client:
        scan_response = client.post(
            "/api/pdf/text-runs",
            data={"page": "1"},
            files=_multipart("scan.pdf", scanned_pdf, "application/pdf"),
        )
        assert scan_response.status_code == 200
        assert scan_response.json()["status"] == "no_text"
        assert scan_response.json()["reason"] == "no_selectable_text"

        protected_response = client.post(
            "/api/pdf/text-runs",
            data={"page": "1"},
            files=_multipart("protected.pdf", protected, "application/pdf"),
        )
        assert protected_response.status_code == 422
        assert protected_response.json()["error"]["code"] == "pdf_password_required"


def test_pdf_text_edit_rejects_stale_run_indices_without_publishing_output(settings, pdf_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.edit_text",
                "options": json.dumps(
                    {"changes": [{"page": 1, "run_index": 499, "text": "Changed"}]}
                ),
            },
            files=_multipart("source.pdf", pdf_bytes, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "failed"
        assert status["error"]["code"] == "stale_selection"
        preview = client.get(f"/api/jobs/{submitted.json()['job_id']}/preview?page=1")
        assert preview.status_code == 409


def test_pdf_edit_accepts_webp_with_transparency(settings, pdf_bytes):
    image = BytesIO()
    Image.new("RGBA", (16, 16), (255, 0, 0, 80)).save(image, "WEBP", lossless=True)
    options = {"kind": "image", "page": 1, "rectangle": [0.1, 0.1, 0.9, 0.9], "color": "#000000"}
    uploads = [
        ("files", ("a.pdf", pdf_bytes, "application/pdf")),
        ("files", ("a.webp", image.getvalue(), "image/webp")),
    ]
    with TestClient(create_app(settings)) as client:
        result = client.post(
            "/api/jobs",
            data={"operation": "pdf.edit", "options": json.dumps(options)},
            files=uploads,
        )
        assert result.status_code == 202
        assert process_one_job(settings)
        response = client.get(result.json()["status_url"] + "/download")
        assert response.status_code == 200
        with pymupdf.open(stream=response.content, filetype="pdf") as document:
            assert document[0].get_images()[0][1] != 0


def test_password_protection_and_unlock_do_not_store_password_in_job_options(
    settings, pdf_bytes, caplog
):
    password = "long secret 123"
    with TestClient(create_app(settings)) as client:
        request = client.post(
            "/api/jobs",
            data={"operation": "pdf.protect", "password": password},
            files=_multipart("a.pdf", pdf_bytes, "application/pdf"),
        )
        assert request.status_code == 202
        job_id = request.json()["job_id"]
        with sqlite3.connect(settings.database_path) as connection:
            options = connection.execute(
                "SELECT options_json FROM conversion_jobs WHERE id = ?", (job_id,)
            ).fetchone()[0]
        assert password not in options
        assert process_one_job(settings)
        assert not (settings.jobs_dir / job_id / "secret").exists()
        protected = client.get(request.json()["status_url"] + "/download")
        assert protected.status_code == 200
        with pymupdf.open(stream=protected.content, filetype="pdf") as document:
            assert document.needs_pass
            assert not document.authenticate("wrong")
            assert document.authenticate(password)
            assert document.page_count == 2
        wrong = client.post(
            "/api/jobs",
            data={"operation": "pdf.unlock", "password": "wrong"},
            files=_multipart("protected.pdf", protected.content, "application/pdf"),
        )
        assert wrong.status_code == 422
        assert wrong.json()["error"]["code"] == "invalid_file"
        unlocked = client.post(
            "/api/jobs",
            data={"operation": "pdf.unlock", "password": password},
            files=_multipart("protected.pdf", protected.content, "application/pdf"),
        )
        assert unlocked.status_code == 202
        assert process_one_job(settings)
        output = client.get(unlocked.json()["status_url"] + "/download")
        with pymupdf.open(stream=output.content, filetype="pdf") as document:
            assert not document.needs_pass
            assert document[0].get_text().strip() == "Test page 1"
        assert password not in caplog.text


def test_web_startup_removes_legacy_password_sidecars(settings):
    settings.prepare()
    job_id = "5aa57bb1-c66a-463f-938d-c229e83c1729"
    job_dir = settings.jobs_dir / job_id
    job_dir.mkdir()
    sidecar = job_dir / "secret"
    sidecar.write_text("legacy-password", encoding="utf-8")

    with TestClient(create_app(settings)):
        assert not sidecar.exists()


@pytest.mark.parametrize(
    "password,code",
    [(None, "pdf_password_required"), ("wrong-password", "pdf_password_invalid")],
)
def test_merge_rejects_missing_or_invalid_pdf_password_before_queueing(settings, password, code):
    protected = _encrypted_pdf("Protected source", "correct-password")
    multipart = [
        ("files", ("first.pdf", protected, "application/pdf")),
        ("files", ("second.pdf", protected, "application/pdf")),
    ]
    if password is not None:
        multipart.extend(
            [
                ("pdf_passwords", (None, password)),
                ("pdf_passwords", (None, "correct-password")),
            ]
        )
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.merge"},
            files=multipart,
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == code
    assert response.json()["error"]["filename"] == "first.pdf"
    assert response.json()["error"]["file_index"] == 0


def test_merge_reports_the_second_file_when_its_password_is_wrong(settings, pdf_bytes):
    protected = _encrypted_pdf("Protected second source", "correct-password")
    multipart = [
        ("files", ("first.pdf", pdf_bytes, "application/pdf")),
        ("files", ("second.pdf", protected, "application/pdf")),
        ("pdf_passwords", (None, "")),
        ("pdf_passwords", (None, "wrong-password")),
    ]
    with TestClient(create_app(settings)) as client:
        response = client.post("/api/jobs", data={"operation": "pdf.merge"}, files=multipart)

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "pdf_password_invalid"
    assert response.json()["error"]["filename"] == "second.pdf"
    assert response.json()["error"]["file_index"] == 1


@pytest.mark.parametrize("operation", ["pdf.merge", "pdf.organize"])
def test_multi_source_pdf_workflows_use_each_input_password_and_keep_it_ephemeral(
    settings, operation, caplog
):
    first_password = "first-file-password"
    second_password = "second-file-password"
    first = _encrypted_pdf("First protected page", first_password)
    second = _encrypted_pdf("Second protected page", second_password)
    multipart = [
        ("files", ("first.pdf", first, "application/pdf")),
        ("files", ("second.pdf", second, "application/pdf")),
        ("pdf_passwords", (None, first_password)),
        ("pdf_passwords", (None, second_password)),
    ]
    data = {"operation": operation}
    if operation == "pdf.organize":
        data["options"] = json.dumps({"pages": [[1, 1], [2, 1]]})

    with TestClient(create_app(settings)) as client:
        submitted = client.post("/api/jobs", data=data, files=multipart)
        assert submitted.status_code == 202
        assert first_password not in json.dumps(submitted.json())
        assert second_password not in json.dumps(submitted.json())
        job_id = submitted.json()["job_id"]
        with sqlite3.connect(settings.database_path) as connection:
            options = connection.execute(
                "SELECT options_json FROM conversion_jobs WHERE id = ?", (job_id,)
            ).fetchone()[0]
        assert first_password not in options
        assert second_password not in options
        assert not (settings.jobs_dir / job_id / "secret").exists()
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "succeeded"
        assert first_password not in json.dumps(status)
        assert second_password not in json.dumps(status)
        downloaded = client.get(status["download_url"])
        assert downloaded.status_code == 200
        with pymupdf.open(stream=downloaded.content, filetype="pdf") as result:
            assert [page.get_text().strip() for page in result] == [
                "First protected page",
                "Second protected page",
            ]
        assert require_app(client).state.credential_broker._take(job_id) is None
    assert first_password not in caplog.text
    assert second_password not in caplog.text


def test_merge_accepts_mixed_unencrypted_and_password_protected_sources(settings, pdf_bytes):
    password = "only-second-file-password"
    protected = _encrypted_pdf("Protected second page", password)
    multipart = [
        ("files", ("plain.pdf", pdf_bytes, "application/pdf")),
        ("files", ("protected.pdf", protected, "application/pdf")),
        ("pdf_passwords", (None, "")),
        ("pdf_passwords", (None, password)),
    ]
    with TestClient(create_app(settings)) as client:
        submitted = client.post("/api/jobs", data={"operation": "pdf.merge"}, files=multipart)
        assert submitted.status_code == 202
        assert process_one_job(settings)
        downloaded = client.get(submitted.json()["status_url"] + "/download")
        with pymupdf.open(stream=downloaded.content, filetype="pdf") as result:
            assert [page.get_text().strip() for page in result] == [
                "Test page 1",
                "Test page 2",
                "Protected second page",
            ]


def test_split_pdf_accepts_password_and_returns_unencrypted_pages(settings, caplog):
    password = "split-password"
    protected = _encrypted_pdf("Protected split page", password)
    multipart = [
        ("files", ("protected.pdf", protected, "application/pdf")),
        ("pdf_passwords", (None, password)),
    ]
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.split", "options": '{"ranges":"1"}'},
            files=multipart,
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        assert password not in json.dumps(submitted.json())
        with sqlite3.connect(settings.database_path) as connection:
            options = connection.execute(
                "SELECT options_json FROM conversion_jobs WHERE id = ?", (job_id,)
            ).fetchone()[0]
        assert password not in options
        assert not (settings.jobs_dir / job_id / "secret").exists()
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        assert status["state"] == "succeeded"
        assert password not in json.dumps(status)
        downloaded = client.get(status["download_url"])
        with ZipFile(BytesIO(downloaded.content)) as archive:
            assert archive.namelist() == ["protected-part-1.pdf"]
            with pymupdf.open(stream=archive.read(archive.namelist()[0]), filetype="pdf") as result:
                assert not result.needs_pass
                assert result[0].get_text().strip() == "Protected split page"
        assert require_app(client).state.credential_broker._take(job_id) is None
    assert password not in caplog.text


def test_visual_signature_adds_an_image_to_selected_page(settings, pdf_bytes, jpeg_bytes):
    options = {"kind": "image", "page": 2, "rectangle": [0.1, 0.1, 0.9, 0.7], "color": "#000000"}
    uploads = [
        ("files", ("source.pdf", pdf_bytes, "application/pdf")),
        ("files", ("signature.jpg", jpeg_bytes, "image/jpeg")),
    ]
    with TestClient(create_app(settings)) as client:
        page = client.get("/tools/pdf-sign")
        assert page.status_code == 200
        assert "signature" in page.text and "certificado digital" in page.text
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.sign", "options": json.dumps(options)},
            files=uploads,
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        result = client.get(response.json()["status_url"] + "/download")
        assert result.status_code == 200
        with pymupdf.open(stream=result.content, filetype="pdf") as document:
            assert not document[0].get_images()
            assert len(document[1].get_images()) == 1


@pytest.mark.parametrize(
    "operation,password,code",
    [
        ("pdf.protect", "", "invalid_options"),
        ("pdf.protect", "a" * 41, "invalid_options"),
        ("pdf.unlock", "", "invalid_file"),
    ],
)
def test_password_job_rejects_missing_or_oversized_password(
    settings, pdf_bytes, operation, password, code
):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": operation, "password": password},
            files=_multipart("a.pdf", pdf_bytes, "application/pdf"),
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == code


def test_password_job_recovers_after_interruption(settings, pdf_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.protect", "password": "recovery-pass"},
            files=_multipart("a.pdf", pdf_bytes, "application/pdf"),
        )
        job_id = submitted.json()["job_id"]
        assert require_job(claim_next_job(settings.database_path))["id"] == job_id
        assert recover_interrupted_jobs(settings) == 1
        assert process_one_job(settings)
        assert not (settings.jobs_dir / job_id / "secret").exists()
        assert client.get(submitted.json()["status_url"]).json()["state"] == "succeeded"


def test_password_job_fails_safely_after_web_broker_restart(settings, pdf_bytes):
    password = "restart-only-secret"
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.protect", "password": password},
            files=_multipart("source.pdf", pdf_bytes, "application/pdf"),
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        assert require_job(claim_next_job(settings.database_path))["id"] == job_id

    assert recover_interrupted_jobs(settings) == 1
    with TestClient(create_app(settings)) as client:
        assert process_one_job(settings)
        state = client.get(submitted.json()["status_url"]).json()
        assert state["state"] == "failed"
        assert state["error"]["code"] == "credential_handoff_expired"
        assert password not in json.dumps(state)
        assert not (settings.jobs_dir / job_id / "secret").exists()


@pytest.mark.parametrize("operation", ["pdf.merge", "pdf.split", "pdf.organize"])
def test_protected_pdf_jobs_report_expired_handoff_after_web_restart(
    settings, pdf_bytes, operation
):
    password = "restart-only-input-password"
    protected = _encrypted_pdf("Protected input", password)
    multipart = [("files", ("protected.pdf", protected, "application/pdf"))]
    data = {"operation": operation}
    if operation == "pdf.merge":
        multipart.append(("files", ("plain.pdf", pdf_bytes, "application/pdf")))
        multipart.extend([("pdf_passwords", (None, password)), ("pdf_passwords", (None, ""))])
    else:
        multipart.append(("pdf_passwords", (None, password)))
        if operation == "pdf.split":
            data["options"] = json.dumps({"ranges": "1"})
        else:
            data["options"] = json.dumps({"pages": [[1, 1]]})

    with TestClient(create_app(settings)) as client:
        submitted = client.post("/api/jobs", data=data, files=multipart)
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        status_url = submitted.json()["status_url"]
        assert require_job(claim_next_job(settings.database_path))["id"] == job_id

    assert recover_interrupted_jobs(settings) == 1
    with TestClient(create_app(settings)) as client:
        assert process_one_job(settings)
        state = client.get(status_url).json()

    assert state["state"] == "failed"
    assert state["error"]["code"] == "credential_handoff_expired"
    assert password not in json.dumps(state)
    assert not (settings.jobs_dir / job_id / "secret").exists()


def test_protected_pdf_job_reports_expired_handoff_after_ttl(settings):
    password = "expired-input-password"
    protected = _encrypted_pdf("Protected input", password)
    multipart = [
        ("files", ("protected.pdf", protected, "application/pdf")),
        ("pdf_passwords", (None, password)),
    ]
    with TestClient(create_app(settings)) as client:
        require_app(client).state.credential_broker.ttl_seconds = 0.05
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.split", "options": '{"ranges":"1"}'},
            files=multipart,
        )
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        time.sleep(0.1)

        assert process_one_job(settings)
        state = client.get(submitted.json()["status_url"]).json()

    assert state["state"] == "failed"
    assert state["error"]["code"] == "credential_handoff_expired"
    assert password not in json.dumps(state)
    assert "_pdf_input_passwords_submitted" not in state
    assert "options" not in state
    job = get_job(settings.database_path, job_id)
    assert job is not None
    assert job["options"]["_pdf_input_passwords_submitted"] is True
    assert not (settings.jobs_dir / job_id / "secret").exists()


def test_protected_pdf_without_submitted_password_keeps_password_required(
    settings, pdf_bytes, monkeypatch
):
    protected = _encrypted_pdf("Protected input", "correct-password")
    monkeypatch.setattr(
        "i_love_open_converter.http_runtime.inspect_pdf", lambda _path, _password=None: 1
    )
    multipart = [
        ("files", ("protected.pdf", protected, "application/pdf")),
        ("files", ("plain.pdf", pdf_bytes, "application/pdf")),
    ]
    data = {
        "operation": "pdf.merge",
        "options": json.dumps({"_pdf_input_passwords_submitted": True}),
    }
    with TestClient(create_app(settings)) as client:
        submitted = client.post("/api/jobs", data=data, files=multipart)
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]
        job = get_job(settings.database_path, job_id)
        assert job is not None
        assert job["options"]["_pdf_input_passwords_submitted"] is False
        assert (
            "_pdf_input_passwords_submitted"
            not in client.get(submitted.json()["status_url"]).json()
        )

        assert process_one_job(settings)
        state = client.get(submitted.json()["status_url"]).json()

    assert state["state"] == "failed"
    assert state["error"]["code"] == "pdf_password_required"


@pytest.mark.parametrize("operation", ["pdf.merge", "pdf.split", "pdf.organize"])
def test_unprotected_pdf_jobs_still_succeed_when_broker_is_unavailable(
    settings, pdf_bytes, operation, monkeypatch
):
    multipart = [("files", ("first.pdf", pdf_bytes, "application/pdf"))]
    data = {"operation": operation}
    if operation == "pdf.merge":
        multipart.append(("files", ("second.pdf", pdf_bytes, "application/pdf")))
    elif operation == "pdf.split":
        data["options"] = json.dumps({"ranges": "1"})
    else:
        data["options"] = json.dumps({"pages": [[1, 1], [1, 2]]})

    with TestClient(create_app(settings)) as client:
        submitted = client.post("/api/jobs", data=data, files=multipart)
        assert submitted.status_code == 202
        job_id = submitted.json()["job_id"]

    def broker_unavailable(*args, **kwargs):
        raise CredentialBrokerError("The local PDF credential broker is unavailable.")

    monkeypatch.setattr(
        "i_love_open_converter.conversion_dispatch.request_credentials", broker_unavailable
    )
    assert process_one_job(settings)
    job = get_job(settings.database_path, job_id)
    assert job is not None
    assert job["state"] == "succeeded"


def test_redaction_removes_content_and_keeps_other_page_text(settings):
    document = pymupdf.open()
    page = document.new_page(width=200, height=200)
    page.insert_text((20, 40), "SECRET_TOKEN")
    page.insert_text((20, 150), "Keep this")
    page.draw_rect(pymupdf.Rect(20, 20, 80, 50), color=(1, 0, 0))
    source = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        for regions in (
            [],
            [{"page": 2, "rectangle": [0, 0, 1, 1]}],
            [{"page": 1, "rectangle": [0, 0, 0, 1]}],
        ):
            invalid = client.post(
                "/api/jobs",
                data={"operation": "pdf.redact", "options": json.dumps({"regions": regions})},
                files=_multipart("a.pdf", source, "application/pdf"),
            )
            assert invalid.status_code == 422
        submitted = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.redact",
                "options": json.dumps({"regions": [{"page": 1, "rectangle": [0, 0, 0.6, 0.35]}]}),
            },
            files=_multipart("a.pdf", source, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        output = client.get(submitted.json()["status_url"] + "/download")
        assert output.status_code == 200
        with pymupdf.open(stream=output.content, filetype="pdf") as result:
            assert "SECRET_TOKEN" not in result[0].get_text()
            assert "Keep this" in result[0].get_text()
            streams = [
                result.xref_stream(xref) or b""
                for xref in range(1, result.xref_length())
                if result.xref_is_stream(xref)
            ]
            assert all(b"SECRET_TOKEN" not in stream for stream in streams)


def test_redaction_blanks_image_pixels_and_removes_overlapping_annotations(settings):
    picture = BytesIO()
    Image.new("RGB", (100, 100), (255, 0, 0)).save(picture, "PNG")
    document = pymupdf.open()
    page = document.new_page(width=100, height=100)
    page.insert_image(page.rect, stream=picture.getvalue())
    annotation = page.add_text_annot((10, 10), "sensitive comment")
    annotation.update()
    data = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.redact",
                "options": json.dumps({"regions": [{"page": 1, "rectangle": [0, 0, 0.5, 1]}]}),
            },
            files=_multipart("a.pdf", data, "application/pdf"),
        )
        assert response.status_code == 202
        assert process_one_job(settings)
        result = client.get(response.json()["status_url"] + "/download")
        with pymupdf.open(stream=result.content, filetype="pdf") as output:
            page = output[0]
            assert not list(page.annots() or [])
            pixmap = page.get_pixmap(colorspace=pymupdf.csRGB, alpha=False)
            rendered = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
            assert rendered.getpixel((20, 60)) == (0, 0, 0)
            assert rendered.getpixel((80, 60)) == (255, 0, 0)
            for image in page.get_images():
                extracted = Image.open(BytesIO(output.extract_image(image[0])["image"])).convert(
                    "RGB"
                )
                assert extracted.getpixel((20, 60)) != (255, 0, 0)


def test_form_fields_are_listed_filled_and_unsupported_rejected(settings):
    document = pymupdf.open()
    page = document.new_page(width=300, height=300)
    for kind, name, rect, value in [
        (pdf_constants.PDF_WIDGET_TYPE_TEXT, "name", (10, 10, 200, 40), "before"),
        (pdf_constants.PDF_WIDGET_TYPE_CHECKBOX, "consent", (10, 60, 30, 80), "Off"),
        (pdf_constants.PDF_WIDGET_TYPE_TEXT, "unchanged", (10, 100, 200, 130), "keep"),
    ]:
        widget = pymupdf.Widget()
        widget.field_type = kind
        widget.field_name = name
        widget.rect = pymupdf.Rect(rect)
        widget.field_value = value
        page.add_widget(widget)
    data = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        fields = client.post(
            "/api/pdf/fields", files=_multipart("a.pdf", data, "application/pdf")
        ).json()["fields"]
        by_name = {field["name"]: field for field in fields}
        assert by_name["name"]["value"] == "before"
        assert by_name["consent"]["value"] is False
        invalid = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.forms",
                "options": json.dumps({"updates": [{"id": 999999, "value": "bad"}]}),
            },
            files=_multipart("a.pdf", data, "application/pdf"),
        )
        assert invalid.status_code == 422
        updates = [
            {"id": by_name["name"]["id"], "value": "after"},
            {"id": by_name["consent"]["id"], "value": True},
        ]
        result = client.post(
            "/api/jobs",
            data={"operation": "pdf.forms", "options": json.dumps({"updates": updates})},
            files=_multipart("a.pdf", data, "application/pdf"),
        )
        assert result.status_code == 202
        assert process_one_job(settings)
        output = client.get(result.json()["status_url"] + "/download")
        assert output.status_code == 200
        with pymupdf.open(stream=output.content, filetype="pdf") as filled:
            widgets = {widget.field_name: widget.field_value for widget in filled[0].widgets()}
            assert widgets["name"] == "after"
            assert widgets["consent"] not in (None, "Off", False)
            assert widgets["unchanged"] == "keep"


def test_readonly_form_field_is_reported_and_cannot_be_changed(settings):
    document = pymupdf.open()
    page = document.new_page()
    widget = pymupdf.Widget()
    widget.field_type = pdf_constants.PDF_WIDGET_TYPE_TEXT
    widget.field_name = "read-only"
    widget.field_flags = pdf_constants.PDF_FIELD_IS_READ_ONLY
    widget.field_value = "original"
    widget.rect = pymupdf.Rect(10, 10, 200, 40)
    page.add_widget(widget)
    data = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        field = client.post(
            "/api/pdf/fields", files=_multipart("a.pdf", data, "application/pdf")
        ).json()["fields"][0]
        assert field["type"] == "unsupported"
        result = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.forms",
                "options": json.dumps({"updates": [{"id": field["id"], "value": "changed"}]}),
            },
            files=_multipart("a.pdf", data, "application/pdf"),
        )
        assert result.status_code == 422
        assert result.json()["error"]["code"] == "invalid_options"


def test_redaction_rejects_existing_pending_annotations_on_selected_page(settings):
    document = pymupdf.open()
    page = document.new_page(width=100, height=100)
    page.add_redact_annot(pymupdf.Rect(50, 50, 90, 90))
    data = document.tobytes()
    document.close()
    with TestClient(create_app(settings)) as client:
        result = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.redact",
                "options": json.dumps({"regions": [{"page": 1, "rectangle": [0, 0, 0.4, 0.4]}]}),
            },
            files=_multipart("a.pdf", data, "application/pdf"),
        )
        assert result.status_code == 202
        assert process_one_job(settings)
        assert client.get(result.json()["status_url"]).json()["state"] == "failed"
        assert client.get(result.json()["status_url"] + "/download").status_code == 409


def test_home_page_has_image_and_pdf_groups_and_local_assets(settings):
    with TestClient(create_app(settings)) as client:
        response = client.get("/")
        script = client.get("/static/js/app.js").text

    assert response.status_code == 200
    assert "Imagens" in response.text
    assert "PDF" in response.text
    assert "image.convert" in response.text
    assert "https://" not in response.text
    assert response.text.count('class="tool-card"') + response.text.count('class="tool-card ') == 52
    assert "Fluxos de trabalho" in response.text
    assert "PDF para Markdown" in response.text
    assert "Desfocar cara" in response.text
    assert 'data-category="workflows"' in response.text
    assert 'data-category="img-optimize"' in response.text
    assert 'data-tool="image.meme"' in response.text
    assert 'data-tool="image.upscale"' in response.text
    assert 'data-tool="image.remove_background"' in response.text
    assert 'id="first-use-title"' in response.text
    assert 'data-pt="O que você precisa fazer?"' in response.text
    assert 'data-en="What do you need to do?"' in response.text
    assert 'data-starter-tool="pdf.compress"' in response.text
    assert 'data-starter-tool="pdf.merge"' in response.text
    assert 'href="/tools/pdf-to-word"' in response.text
    assert 'data-starter-tool="image.compress"' in response.text
    assert response.text.count('class="starter-action"') == 4
    assert 'value="GIF" data-format-for="image.convert,image.from_jpg"' in response.text
    assert 'data-tool="image.blur_faces"' in response.text
    assert 'data-option="remove-background-note"' in response.text
    assert 'id="upscale-dimensions"' in response.text
    assert 'id="meme-top-text"' in response.text
    assert 'memeTitle: "Criar meme"' in script
    assert 'memeTitle: "Create meme"' in script
    assert 'convertHint: "JPEG, PNG, GIF estático ou WebP"' in script
    assert 'convertHint: "JPEG, PNG, static GIF, or WebP"' in script
    assert 'memeTopLabel: "Texto superior"' in script
    assert 'memeTopLabel: "Top text"' in script
    assert 'memeBottomLabel: "Texto inferior"' in script
    assert 'memeBottomLabel: "Bottom text"' in script
    assert 'operation !== "image.meme"' in script
    assert 'upscaleTitle: "Melhorar imagem"' in script
    assert 'upscaleTitle: "Upscale image"' in script
    assert 'upscaleScaleLabel: "Escala"' in script
    assert 'upscaleScaleLabel: "Scale"' in script
    assert 'removeBackgroundTitle: "Remover fundo"' in script
    assert 'removeBackgroundTitle: "Remove background"' in script
    assert 'blurFacesTitle: "Desfocar cara"' in script
    assert 'blurFacesTitle: "Blur faces"' in script
    assert 'blurFacesHint: "Desfoque frontal e de perfil local; até 40 MP."' in script
    assert 'blurFacesHint: "Blur frontal and profile faces locally; up to 40 MP."' in script
    assert 'data-option="blur-faces-note"' in response.text
    assert 'imageCount: "18 available"' in script
    assert 'data-tool="image.blur_plates"' in response.text
    assert 'data-tool="image.blur_regions"' in response.text
    assert 'data-i18n-aria="blurRegionsLabel"' in response.text
    assert 'blurRegionsLabel: "Seleção de regiões"' in script
    assert 'blurRegionsLabel: "Region selection"' in script
    assert 'blurRegionsPreviewLabel: "Prévia da imagem para seleção de regiões"' in script
    assert 'blurRegionsPreviewLabel: "Image preview for region selection"' in script
    assert 'removeBackgroundHint: "Remoção local com IA; PNG transparente até 40 MP."' in script
    assert 'removeBackgroundHint: "Local AI removal; transparent PNG up to 40 MP."' in script
    assert '"image.remove_background": "removeBackgroundTitle"' in script
    assert 'upscaleDimensions: "Saída estimada: {width} × {height} px ({megapixels} MP)."' in script
    assert (
        'upscaleDimensions: "Estimated output: {width} × {height} px ({megapixels} MP)."' in script
    )
    assert "createImageBitmap(currentFiles[0])" in script
    assert 'document.querySelector("#upscale-scale").addEventListener("change"' in script


def test_meme_generator_creates_local_jpeg_and_rejects_invalid_requests(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={
                "operation": "image.meme",
                "options": json.dumps({"top_text": "WHEN IT WORKS", "bottom_text": "FIRST TRY"}),
            },
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        download = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")

        empty = client.post(
            "/api/jobs",
            data={"operation": "image.meme", "options": json.dumps({"top_text": "  "})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        too_long = client.post(
            "/api/jobs",
            data={"operation": "image.meme", "options": json.dumps({"bottom_text": "x" * 301})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        multiple = client.post(
            "/api/jobs",
            data={"operation": "image.meme", "options": json.dumps({"top_text": "MEME"})},
            files=[
                ("files", ("one.jpg", jpeg_bytes, "image/jpeg")),
                ("files", ("two.jpg", jpeg_bytes, "image/jpeg")),
            ],
        )
        unsupported_extension = client.post(
            "/api/jobs",
            data={"operation": "image.meme", "options": json.dumps({"top_text": "MEME"})},
            files=_multipart("photo.gif", jpeg_bytes),
        )
        invalid_content = client.post(
            "/api/jobs",
            data={"operation": "image.meme", "options": json.dumps({"top_text": "MEME"})},
            files=_multipart("photo.jpg", b"not an image"),
        )
        invalid_format = client.post(
            "/api/jobs",
            data={
                "operation": "image.meme",
                "options": json.dumps({"top_text": "MEME", "format": "BMP"}),
            },
            files=_multipart("photo.jpg", jpeg_bytes),
        )

    assert download.status_code == 200
    assert download.headers["content-type"] == "image/jpeg"
    with Image.open(BytesIO(download.content)) as meme:
        assert meme.format == "JPEG"
        assert meme.size == (16, 12)
    for response in (empty, too_long, multiple, invalid_format):
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_options"
    assert unsupported_extension.status_code == 415
    assert invalid_content.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 1


def test_meme_worker_failure_has_no_partial_download(settings, jpeg_bytes, monkeypatch):
    from i_love_open_converter.image_ops import InvalidImageError

    def fail_processing(*_args, **_kwargs):
        raise InvalidImageError

    monkeypatch.setattr("i_love_open_converter.conversion_dispatch.process_image", fail_processing)
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.meme", "options": json.dumps({"top_text": "MEME"})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"])
        download = client.get(f"{submitted.json()['status_url']}/download")

    assert status.json()["state"] == "failed"
    assert download.status_code == 409
    assert not (settings.jobs_dir / submitted.json()["job_id"] / "input").exists()
    assert not list((settings.jobs_dir / submitted.json()["job_id"] / "output").glob("*"))


def test_upscale_job_uses_selected_scale_and_rejects_bad_options(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.upscale", "options": json.dumps({"scale": 4})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        download = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")

        invalid_scale = client.post(
            "/api/jobs",
            data={"operation": "image.upscale", "options": json.dumps({"scale": 3})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        invalid_format = client.post(
            "/api/jobs",
            data={
                "operation": "image.upscale",
                "options": json.dumps({"scale": 2, "format": "BMP"}),
            },
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        multiple = client.post(
            "/api/jobs",
            data={"operation": "image.upscale", "options": json.dumps({"scale": 2})},
            files=[
                ("files", ("one.jpg", jpeg_bytes, "image/jpeg")),
                ("files", ("two.jpg", jpeg_bytes, "image/jpeg")),
            ],
        )

    assert download.status_code == 200
    assert download.headers["content-type"] == "image/png"
    with Image.open(BytesIO(download.content)) as upscaled:
        assert upscaled.size == (64, 48)
    for name, response in (
        ("scale", invalid_scale),
        ("format", invalid_format),
        ("multiple", multiple),
    ):
        assert response.status_code == 422, f"{name}: {response.text}"
        assert response.json()["error"]["code"] == "invalid_options"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 1


def test_upscale_rejects_output_over_40_megapixels_before_queue(settings, jpeg_bytes, monkeypatch):
    from i_love_open_converter import http_runtime as main

    monkeypatch.setattr(main, "inspect_image_dimensions", lambda _path: (5000, 5000))
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.upscale", "options": json.dumps({"scale": 2})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_upscale_worker_failure_has_no_partial_download(settings, jpeg_bytes, monkeypatch):
    from i_love_open_converter.image_ops import InvalidImageError

    def fail_processing(*_args, **_kwargs):
        raise InvalidImageError

    monkeypatch.setattr("i_love_open_converter.conversion_dispatch.process_image", fail_processing)
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.upscale", "options": json.dumps({"scale": 2})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"])
        download = client.get(f"{submitted.json()['status_url']}/download")

    assert status.json()["state"] == "failed"
    assert download.status_code == 409
    assert not list((settings.jobs_dir / submitted.json()["job_id"] / "output").glob("*"))


def test_background_removal_creates_transparent_png_and_rejects_other_formats(
    settings, jpeg_bytes, monkeypatch
):
    from i_love_open_converter import image_ops

    def remove_background(image):
        result = image.convert("RGBA")
        result.putpixel((0, 0), (0, 0, 0, 0))
        return result

    monkeypatch.setattr(image_ops, "_remove_image_background", remove_background)
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.remove_background"},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        download = client.get(f"{submitted.json()['status_url']}/download")
        invalid_format = client.post(
            "/api/jobs",
            data={
                "operation": "image.remove_background",
                "options": json.dumps({"format": "JPEG"}),
            },
            files=_multipart("photo.jpg", jpeg_bytes),
        )

    assert download.status_code == 200
    assert download.headers["content-type"] == "image/png"
    with Image.open(BytesIO(download.content)) as result:
        assert result.mode == "RGBA"
        assert read_pixel(result, (0, 0))[3] == 0
        assert result.size == (16, 12)
    assert invalid_format.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 1


def test_background_removal_rejects_multiple_files_and_over_40_megapixels(
    settings, jpeg_bytes, monkeypatch
):
    from i_love_open_converter import http_runtime as main

    multiple = [
        ("files", ("one.jpg", jpeg_bytes, "image/jpeg")),
        ("files", ("two.jpg", jpeg_bytes, "image/jpeg")),
    ]
    with TestClient(create_app(settings)) as client:
        missing = client.post(
            "/api/jobs",
            content=(
                b'--remove-bg\r\nContent-Disposition: form-data; name="operation"\r\n\r\n'
                b"image.remove_background\r\n--remove-bg--\r\n"
            ),
            headers={"Content-Type": "multipart/form-data; boundary=remove-bg"},
        )
        multiple_response = client.post(
            "/api/jobs",
            data={"operation": "image.remove_background"},
            files=multiple,
        )
        monkeypatch.setattr(main, "inspect_image_dimensions", lambda _path: (5000, 9000))
        oversized = client.post(
            "/api/jobs",
            data={"operation": "image.remove_background"},
            files=_multipart("photo.jpg", jpeg_bytes),
        )

    assert missing.status_code == multiple_response.status_code == 422
    assert oversized.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_background_removal_worker_failure_has_no_partial_output(settings, jpeg_bytes, monkeypatch):
    from i_love_open_converter import image_ops

    def fail_background_removal(_image):
        raise image_ops.InvalidImageError

    monkeypatch.setattr(image_ops, "_remove_image_background", fail_background_removal)
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.remove_background"},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"])
        download = client.get(f"{submitted.json()['status_url']}/download")

    assert status.json()["state"] == "failed"
    assert download.status_code == 409
    assert not list((settings.jobs_dir / submitted.json()["job_id"] / "output").glob("*"))


def test_face_blur_no_faces_fails_without_downloadable_output(settings, jpeg_bytes, monkeypatch):
    from i_love_open_converter import image_ops

    monkeypatch.setattr(image_ops, "_detect_face_regions", lambda _image: [])
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.blur_faces", "options": json.dumps({"format": "PNG"})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"])
        download = client.get(f"{submitted.json()['status_url']}/download")

    assert status.json()["state"] == "failed"
    assert status.json()["error"]["code"] == "no_faces_detected"
    assert download.status_code == 409
    assert not list((settings.jobs_dir / submitted.json()["job_id"] / "output").glob("*"))


def test_blur_tools_are_listed_and_manual_regions_process(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        page = client.get("/")
        submitted = client.post(
            "/api/jobs",
            data={
                "operation": "image.blur_regions",
                "options": json.dumps(
                    {
                        "format": "PNG",
                        "regions": [{"x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8}],
                    }
                ),
            },
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"])
        download = client.get(f"{submitted.json()['status_url']}/download")

    assert 'data-tool="image.blur_plates"' in page.text
    assert 'data-tool="image.blur_regions"' in page.text
    assert 'id="blur-region-canvas"' in page.text
    assert status.json()["state"] == "succeeded"
    assert download.status_code == 200


def test_manual_blur_invalid_region_is_rejected_before_job_creation(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={
                "operation": "image.blur_regions",
                "options": json.dumps(
                    {
                        "format": "PNG",
                        "regions": [{"x": 0.9, "y": 0.9, "width": 0.2, "height": 0.2}],
                    }
                ),
            },
            files=_multipart("photo.jpg", jpeg_bytes),
        )

    assert response.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_plate_blur_no_detection_fails_without_downloadable_output(
    settings, jpeg_bytes, monkeypatch
):
    from i_love_open_converter import image_ops

    monkeypatch.setattr(image_ops, "_detect_plate_regions", lambda _image: [])
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.blur_plates", "options": json.dumps({"format": "PNG"})},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"])
        download = client.get(f"{submitted.json()['status_url']}/download")

    assert status.json()["state"] == "failed"
    assert status.json()["error"]["code"] == "no_plates_detected"
    assert download.status_code == 409
    assert not list((settings.jobs_dir / submitted.json()["job_id"] / "output").glob("*"))


@pytest.mark.parametrize("operation", ["image.blur_plates", "image.blur_regions"])
@pytest.mark.parametrize(
    "rejection", ["no_file", "multiple_files", "invalid_format", "unsupported_input", "over_40_mp"]
)
def test_sensitive_blur_api_rejects_invalid_requests(
    operation, rejection, settings, jpeg_bytes, monkeypatch
):
    from i_love_open_converter import http_runtime as main

    options = {"format": "PNG"}
    if operation == "image.blur_regions":
        options["regions"] = [{"x": 0.1, "y": 0.1, "width": 0.8, "height": 0.8}]
    data = {"operation": operation, "options": json.dumps(options)}
    files = _multipart("photo.jpg", jpeg_bytes)
    if rejection == "no_file":
        files = []
    elif rejection == "multiple_files":
        files = [
            ("files", ("one.jpg", jpeg_bytes, "image/jpeg")),
            ("files", ("two.jpg", jpeg_bytes, "image/jpeg")),
        ]
    elif rejection == "invalid_format":
        options["format"] = "BMP"
        data["options"] = json.dumps(options)
    elif rejection == "unsupported_input":
        files = _multipart("photo.svg", b"<svg/>", "image/svg+xml")
    elif rejection == "over_40_mp":
        monkeypatch.setattr(main, "inspect_image_dimensions", lambda _path: (5000, 9000))

    with TestClient(create_app(settings)) as client:
        response = client.post("/api/jobs", data=data, files=files)

    assert response.status_code in {400, 415, 422}
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_face_blur_rejects_multiple_files_and_over_40_megapixels(settings, jpeg_bytes, monkeypatch):
    from i_love_open_converter import http_runtime as main

    multiple = [
        ("files", ("one.jpg", jpeg_bytes, "image/jpeg")),
        ("files", ("two.jpg", jpeg_bytes, "image/jpeg")),
    ]
    with TestClient(create_app(settings)) as client:
        multiple_response = client.post(
            "/api/jobs",
            data={"operation": "image.blur_faces"},
            files=multiple,
        )
        monkeypatch.setattr(main, "inspect_image_dimensions", lambda _path: (5000, 9000))
        oversized = client.post(
            "/api/jobs",
            data={"operation": "image.blur_faces"},
            files=_multipart("photo.jpg", jpeg_bytes),
        )

    assert multiple_response.status_code == 422
    assert oversized.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_pdf_markup_tools_open_with_upload_first_screens(settings):
    with TestClient(create_app(settings)) as client:
        watermark = client.get("/tools/pdf-watermark")
        numbers = client.get("/tools/pdf-page-numbers")
        script = client.get("/static/js/pdf-tool.js")

    assert watermark.status_code == numbers.status_code == script.status_code == 200
    for response in (watermark, numbers):
        assert 'id="upload-step"' in response.text
        assert 'id="options-step" class="pdf-options" hidden' in response.text
        assert 'type="file" accept="application/pdf,.pdf"' in response.text
        assert 'data-pt="Remover arquivo"' in response.text
    assert "Inserir marca d'água em um PDF" in watermark.text
    assert "Inserir números de páginas a um PDF" in numbers.text
    assert 'id="page-selection"' in numbers.text
    assert 'value="range" data-pt="Intervalo de páginas"' in numbers.text
    assert 'id="range-start"' in numbers.text
    assert 'id="range-end"' in numbers.text
    assert 'id="skip-first"' in numbers.text
    assert 'id="facing-pages" type="checkbox"' in numbers.text
    assert 'page_range_out_of_bounds: "pageRangeOutOfBounds"' in script.text
    assert "A seleção excede o PDF" in script.text
    assert "The selection exceeds this {pages}-page PDF" in script.text


def test_pdf_ocr_page_and_catalog_card_are_available_in_two_languages(settings):
    with TestClient(create_app(settings)) as client:
        home = client.get("/")
        page = client.get("/tools/pdf-ocr")
        script = client.get("/static/js/pdf-ocr.js")

    assert home.status_code == page.status_code == script.status_code == 200
    assert 'href="/tools/pdf-ocr"' in home.text
    assert 'data-pt="OCR PDF" data-en="OCR PDF"' in home.text
    assert 'accept="application/pdf,.pdf"' in page.text
    assert 'value="por+eng"' in page.text
    assert 'value="por"' in page.text
    assert 'value="eng"' in page.text
    assert "é local" in page.text
    assert "up to 20 pages" in page.text
    assert "Crie uma camada de texto pesquisável" in page.text
    assert "Add a searchable text layer" in page.text
    assert "body.append('operation', 'pdf.ocr')" in script.text
    assert "ocr_no_text" in script.text


def test_pdf_ocr_creates_searchable_download_with_selected_language(
    settings, pdf_bytes, monkeypatch
):
    from shutil import copyfile

    from i_love_open_converter import pdf_ops

    used_languages = []

    def make_searchable(source, destination, language):
        used_languages.append(language)
        destination.parent.mkdir(parents=True, exist_ok=True)
        copyfile(source, destination)
        return destination

    monkeypatch.setattr(pdf_ops, "make_searchable_pdf", make_searchable)
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.ocr", "options": json.dumps({"language": "por"})},
            files=_multipart("scanned.pdf", pdf_bytes, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        download = client.get(submitted.json()["status_url"] + "/download")

    assert used_languages == ["por"]
    assert status["state"] == "succeeded"
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/pdf"
    with pymupdf.open(stream=download.content, filetype="pdf") as document:
        assert document.page_count == 2
        assert "Test page 1" in document[0].get_text()


def test_pdf_ocr_rejects_invalid_language_and_more_than_20_pages_before_queue(settings, pdf_bytes):
    large_document = pymupdf.open()
    for _ in range(21):
        large_document.new_page()
    large_pdf = large_document.tobytes()
    large_document.close()

    with TestClient(create_app(settings)) as client:
        invalid_language = client.post(
            "/api/jobs",
            data={"operation": "pdf.ocr", "options": json.dumps({"language": "xyz"})},
            files=_multipart("scan.pdf", pdf_bytes, "application/pdf"),
        )
        too_many_pages = client.post(
            "/api/jobs",
            data={"operation": "pdf.ocr", "options": json.dumps({"language": "eng"})},
            files=_multipart("scan.pdf", large_pdf, "application/pdf"),
        )

    assert invalid_language.status_code == 422
    assert invalid_language.json()["error"]["code"] == "invalid_options"
    assert too_many_pages.status_code == 422
    assert too_many_pages.json()["error"]["code"] == "page_limit_exceeded"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


@pytest.mark.parametrize("operation", ["pdf.to_markdown", "pdf.summary", "pdf.translate"])
def test_text_pdf_ocr_options_validate_language_and_page_limit(settings, pdf_bytes, operation):
    options = {"ocr": True, "language": "xyz"}
    if operation == "pdf.translate":
        options.update({"from": "en", "to": "pt-BR"})
    large_document = pymupdf.open()
    for _ in range(21):
        large_document.new_page()
    large_pdf = large_document.tobytes()
    large_document.close()
    options["language"] = "por"

    with TestClient(create_app(settings)) as client:
        invalid_language = client.post(
            "/api/jobs",
            data={"operation": operation, "options": json.dumps({**options, "language": "xyz"})},
            files=_multipart("scan.pdf", pdf_bytes, "application/pdf"),
        )
        too_many_pages = client.post(
            "/api/jobs",
            data={"operation": operation, "options": json.dumps(options)},
            files=_multipart("large-scan.pdf", large_pdf, "application/pdf"),
        )

    assert invalid_language.status_code == 422
    assert invalid_language.json()["error"]["code"] == "invalid_options"
    assert too_many_pages.status_code == 422
    assert too_many_pages.json()["error"]["code"] == "page_limit_exceeded"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


@pytest.mark.parametrize("operation", ["pdf.to_markdown", "pdf.summary", "pdf.translate"])
def test_text_pdf_ocr_processes_scan_and_removes_temporary_pdf(settings, monkeypatch, operation):
    from pathlib import Path
    from types import SimpleNamespace

    from i_love_open_converter import pdf_ops

    source_document = pymupdf.open()
    source_document.new_page()
    scanned_pdf = source_document.tobytes()
    source_document.close()
    used_languages = []
    recognized_text = "OCR recognized text"

    def make_searchable(source, destination, language):
        used_languages.append(language)
        document = pymupdf.open(source)
        assert all(not page.get_text().strip() for page in document)
        document[0].insert_text((40, 60), recognized_text)
        destination.parent.mkdir(parents=True, exist_ok=True)
        document.save(destination)
        document.close()
        return destination

    def summarize(source, destination):
        with pymupdf.open(source) as document:
            destination.write_text(document[0].get_text().strip(), encoding="utf-8")

    def translate(source, destination, _source_language, _target_language):
        with pymupdf.open(source) as document:
            document.save(destination)

    monkeypatch.setattr(pdf_ops, "make_searchable_pdf", make_searchable)
    monkeypatch.setattr(pdf_ops, "summarize_pdf", summarize)
    monkeypatch.setattr(pdf_ops, "translate_pdf", translate)

    if operation == "pdf.to_markdown":

        def convert_markdown(command, **_kwargs):
            source = Path(command[-2])
            output_dir = Path(command[-1])
            with pymupdf.open(source) as document:
                text = document[0].get_text().strip()
            (output_dir / "document.md").write_text(text, encoding="utf-8")
            return SimpleNamespace(returncode=0)

        monkeypatch.setattr(pdf_ops.subprocess, "run", convert_markdown)

    options = {"ocr": True, "language": "por"}
    if operation == "pdf.translate":
        options.update({"from": "en", "to": "pt-BR"})
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": operation, "options": json.dumps(options)},
            files=_multipart("scan.pdf", scanned_pdf, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        downloaded = client.get(status["download_url"])
        job_id = submitted.json()["job_id"]

    assert status["state"] == "succeeded"
    assert used_languages == ["por"]
    assert not (settings.jobs_dir / job_id / "output" / "ocr-input.pdf").exists()
    if operation == "pdf.to_markdown":
        with ZipFile(BytesIO(downloaded.content)) as archive:
            assert archive.read("document.md").decode("utf-8") == recognized_text
    elif operation == "pdf.summary":
        assert downloaded.text == recognized_text
    else:
        with pymupdf.open(stream=downloaded.content, filetype="pdf") as document:
            assert recognized_text in document[0].get_text()


def test_pdf_ocr_no_text_failure_removes_partial_output(settings, pdf_bytes, monkeypatch):
    from i_love_open_converter import pdf_ops, worker
    from i_love_open_converter.ocr_ops import NoOcrTextError

    called = []
    error_codes = []
    original_mark_failed = worker.mark_failed

    def track_failure(database_path, job_id, code, message, retention_hours):
        error_codes.append(code)
        original_mark_failed(database_path, job_id, code, message, retention_hours)

    def no_text(_source, destination, _language):
        called.append(True)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_bytes(b"partial")
        raise NoOcrTextError

    monkeypatch.setattr(pdf_ops, "make_searchable_pdf", no_text)
    monkeypatch.setattr(worker, "mark_failed", track_failure)
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.ocr"},
            files=_multipart("scan.pdf", pdf_bytes, "application/pdf"),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        download = client.get(submitted.json()["status_url"] + "/download")

    assert status["state"] == "failed"
    assert called == [True]
    assert error_codes == ["ocr_no_text"]
    assert status["error"]["code"] == "ocr_no_text"
    assert download.status_code == 409
    assert not (settings.jobs_dir / submitted.json()["job_id"] / "output").exists()


def test_worker_status_is_separate_and_queued_jobs_recover(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/api/worker-status").json() == {"available": False}

        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        status_url = submitted.json()["status_url"]
        record_worker_heartbeat(
            settings.database_path,
            now=datetime(2020, 1, 1, tzinfo=UTC),
        )
        queued = client.get(status_url).json()
        assert queued["state"] == "queued"
        assert queued["worker_available"] is False

        record_worker_heartbeat(settings.database_path)
        assert client.get("/api/worker-status").json() == {"available": True}
        assert client.get(status_url).json()["worker_available"] is True

        assert process_one_job(settings)
        assert client.get(status_url).json()["state"] == "succeeded"


def test_convert_job_moves_from_queued_to_downloadable(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("paisagem.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        payload = submitted.json()
        assert payload["state"] == "queued"
        assert payload["status_url"] == f"/api/jobs/{payload['job_id']}"

        queued = client.get(payload["status_url"])
        assert queued.status_code == 200
        assert queued.json()["state"] == "queued"
        assert queued.json()["worker_available"] is False
        not_ready = client.get(f"{payload['status_url']}/download")
        assert not_ready.status_code == 409
        assert not_ready.json()["error"]["code"] == "job_not_ready"

        assert process_one_job(settings) is True
        succeeded = client.get(payload["status_url"])
        assert succeeded.status_code == 200
        assert succeeded.json()["state"] == "succeeded"
        assert succeeded.json()["files"][0]["name"] == "paisagem.png"
        assert succeeded.json()["input_size_bytes"] == len(jpeg_bytes)
        assert not (settings.jobs_dir / payload["job_id"] / "input").exists()

        download = client.get(succeeded.json()["download_url"])
        assert download.status_code == 200
        assert download.headers["content-type"] == "image/png"
        assert download.headers["cache-control"] == "no-store"
        with Image.open(BytesIO(download.content)) as converted:
            assert converted.format == "PNG"
            assert converted.size == (16, 12)


def test_convert_gif_job_returns_one_static_frame(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"GIF"}'},
            files=_multipart("paisagem.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        download = client.get(status["download_url"])

    assert status["state"] == "succeeded"
    assert status["files"][0]["name"] == "paisagem.gif"
    assert download.status_code == 200
    assert download.headers["content-type"] == "image/gif"
    with Image.open(BytesIO(download.content)) as converted:
        assert converted.format == "GIF"
        assert frame_count(converted) == 1
        assert converted.size == (16, 12)


def test_convert_gif_batch_returns_one_static_gif_per_input(settings, jpeg_bytes):
    files = [
        ("files", ("first.jpg", jpeg_bytes, "image/jpeg")),
        ("files", ("second.jpg", jpeg_bytes, "image/jpeg")),
    ]
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"GIF"}'},
            files=files,
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        status = client.get(submitted.json()["status_url"]).json()
        download = client.get(status["download_url"])

    assert status["state"] == "succeeded"
    assert status["files"][0]["name"] == "converted-images.zip"
    assert download.status_code == 200
    assert download.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(download.content)) as archive:
        assert archive.namelist() == ["first.gif", "second.gif"]
        for name in archive.namelist():
            with Image.open(BytesIO(archive.read(name))) as converted:
                assert converted.format == "GIF"
                assert frame_count(converted) == 1


def test_non_convert_image_operations_do_not_offer_gif(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.resize", "options": '{"width":8,"format":"GIF"}'},
            files=_multipart("paisagem.jpg", jpeg_bytes),
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_invalid_image_content_returns_422(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("broken.jpg", b"not an image"),
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_file"


def test_unknown_image_extension_returns_415(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("image.svg", b"<svg/>", "image/svg+xml"),
        )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_format"


def test_file_over_configured_limit_returns_413(settings):
    oversized_file = b"0" * (1024 * 1024 + 1)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("large.jpg", oversized_file),
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"


def test_per_file_limit_is_enforced_while_multipart_streams(settings):
    oversized_file = b"x" * (1024 * 1024 + 1)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("large.jpg", oversized_file),
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"


def test_total_upload_limit_is_enforced_while_multipart_streams(settings):
    chunk = b"x" * (800 * 1024)
    files = [("files", (f"{index}.jpg", chunk, "image/jpeg")) for index in range(3)]
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=files,
        )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"


def test_file_count_limit_is_enforced_during_multipart_parsing(settings, jpeg_bytes):
    files = [
        ("files", (f"{index}.jpg", jpeg_bytes, "image/jpeg"))
        for index in range(settings.max_files_per_job + 1)
    ]
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=files,
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "too_many_files"


def test_invalid_conversion_options_return_422(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"TIFF"}'},
            files=_multipart("photo.jpg", jpeg_bytes),
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"


def test_unknown_jobs_return_404(settings):
    with TestClient(create_app(settings)) as client:
        response = client.get("/api/jobs/00000000-0000-4000-8000-000000000000")

    assert response.status_code == 404
    assert response.json()["error"]["code"] == "job_not_found"


def test_pdf_merge_requires_multiple_files(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.merge", "options": "{}"},
            files=_multipart("photo.jpg", jpeg_bytes),
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"


def test_input_cleanup_failure_preserves_download_and_retries_at_expiry(
    settings, jpeg_bytes, monkeypatch, caplog
):
    import shutil

    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("private-upload.jpg", jpeg_bytes),
        )
        job_id = submitted.json()["job_id"]
        inputs = settings.jobs_dir / job_id / "input"
        remove_tree = shutil.rmtree

        def locked(path, *, ignore_errors=False):
            if path == inputs:
                raise PermissionError("private-upload.jpg")
            return remove_tree(path, ignore_errors=ignore_errors)

        with monkeypatch.context() as patch:
            patch.setattr(shutil, "rmtree", locked)
            assert process_one_job(settings)
        assert inputs.exists()
        assert "Could not discard input files" in caplog.text
        assert "private-upload.jpg" not in caplog.text
        assert client.get(f"/api/jobs/{job_id}/download").status_code == 200

    with sqlite3.connect(settings.database_path) as connection:
        connection.execute(
            "UPDATE conversion_jobs SET expires_at = '2000-01-01' WHERE id = ?", (job_id,)
        )
    assert cleanup_expired_jobs(settings) == 1
    assert not inputs.exists()


def test_expired_terminal_job_is_removed_with_its_files(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        job_id = submitted.json()["job_id"]
        assert process_one_job(settings)

    job_dir = settings.jobs_dir / job_id
    assert job_dir.exists()
    with sqlite3.connect(settings.database_path) as connection:
        expired = (datetime.now(UTC) - timedelta(hours=1)).isoformat(timespec="seconds")
        connection.execute(
            "UPDATE conversion_jobs SET expires_at = ? WHERE id = ?", (expired, job_id)
        )

    assert cleanup_expired_jobs(settings) == 1
    assert not job_dir.exists()
    with TestClient(create_app(settings)) as client:
        assert client.get(f"/api/jobs/{job_id}").status_code == 404


def test_batch_conversion_disambiguates_existing_suffixes_and_case(settings):
    names = ["photo.png", "photo-3.png", "photo.png", "PHOTO.png", "photo-4.png"]
    files = []
    for width, name in enumerate(names, start=1):
        image = BytesIO()
        Image.new("RGB", (width, 8), "red").save(image, format="PNG")
        files.append(("files", (name, image.getvalue(), "image/png")))

    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"JPEG"}'},
            files=files,
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")

    assert result.status_code == 200
    with ZipFile(BytesIO(result.content)) as archive:
        assert archive.namelist() == [
            "photo.jpg",
            "photo-3.jpg",
            "photo-4.jpg",
            "PHOTO-5.jpg",
            "photo-4-5.jpg",
        ]
        for width, name in enumerate(archive.namelist(), start=1):
            with Image.open(BytesIO(archive.read(name))) as converted:
                assert converted.size == (width, 8)


def test_batch_resize_returns_zip_with_aspect_ratio_preserved(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.resize", "options": '{"width":8,"format":"PNG"}'},
            files=[
                ("files", ("photo.jpg", jpeg_bytes, "image/jpeg")),
                ("files", ("photo.jpg", jpeg_bytes, "image/jpeg")),
            ],
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")

    assert result.status_code == 200
    assert result.headers["content-type"] == "application/zip"
    with ZipFile(BytesIO(result.content)) as archive:
        assert archive.namelist() == ["photo.png", "photo-2.png"]
        with Image.open(BytesIO(archive.read("photo.png"))) as resized:
            assert resized.size == (8, 6)


def test_image_rotate_is_clockwise_and_invalid_dimensions_are_rejected(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        invalid = client.post(
            "/api/jobs",
            data={"operation": "image.resize", "options": '{"width":10001}'},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_options"

        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.rotate", "options": '{"degrees":90}'},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")

    with Image.open(BytesIO(result.content)) as rotated:
        assert rotated.size == (12, 16)


def test_pdf_merge_and_page_range_split(settings, pdf_bytes):
    with TestClient(create_app(settings)) as client:
        merged = client.post(
            "/api/jobs",
            data={"operation": "pdf.merge", "options": "{}"},
            files=[
                ("files", ("one.pdf", pdf_bytes, "application/pdf")),
                ("files", ("two.pdf", pdf_bytes, "application/pdf")),
            ],
        )
        assert merged.status_code == 202
        assert process_one_job(settings)
        merged_pdf = client.get(f"/api/jobs/{merged.json()['job_id']}/download")
        with pymupdf.open(stream=merged_pdf.content, filetype="pdf") as document:
            assert document.page_count == 4

        split = client.post(
            "/api/jobs",
            data={"operation": "pdf.split", "options": '{"ranges":"2,1"}'},
            files={"files": ("two.pdf", pdf_bytes, "application/pdf")},
        )
        assert split.status_code == 202
        assert process_one_job(settings)
        split_zip = client.get(f"/api/jobs/{split.json()['job_id']}/download")
        assert split_zip.headers["content-type"] == "application/zip"
        with ZipFile(BytesIO(split_zip.content)) as archive:
            assert archive.namelist() == ["two-part-1.pdf", "two-part-2.pdf"]
            for filename in archive.namelist():
                with pymupdf.open(stream=archive.read(filename), filetype="pdf") as document:
                    assert document.page_count == 1


def test_pdf_split_extraction_modes_keep_order_and_legacy_contract(settings):
    document = pymupdf.open()
    for page_number in range(1, 4):
        page = document.new_page(width=240, height=120)
        page.insert_text((30, 50), f"Source page {page_number}")
    source = document.tobytes()
    document.close()

    with TestClient(create_app(settings)) as client:
        invalid_mode = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.split",
                "options": json.dumps({"ranges": "1", "split_mode": []}),
            },
            files=_multipart("source.pdf", source, "application/pdf"),
        )
        assert invalid_mode.status_code == 422

        combined = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.split",
                "options": json.dumps({"ranges": "3,1", "split_mode": "extract"}),
            },
            files=_multipart("source.pdf", source, "application/pdf"),
        )
        assert combined.status_code == 202
        assert process_one_job(settings)
        combined_pdf = client.get(f"/api/jobs/{combined.json()['job_id']}/download")
        assert combined_pdf.headers["content-type"] == "application/pdf"
        with pymupdf.open(stream=combined_pdf.content, filetype="pdf") as result:
            assert [page.get_text().strip() for page in result] == [
                "Source page 1",
                "Source page 3",
            ]

        separate = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.split",
                "options": json.dumps({"ranges": "3,1", "split_mode": "pages"}),
            },
            files=_multipart("source.pdf", source, "application/pdf"),
        )
        assert separate.status_code == 202
        assert process_one_job(settings)
        separate_zip = client.get(f"/api/jobs/{separate.json()['job_id']}/download")
        assert separate_zip.headers["content-type"] == "application/zip"
        with ZipFile(BytesIO(separate_zip.content)) as archive:
            assert archive.namelist() == ["source-page-1.pdf", "source-page-3.pdf"]
            separate_text = []
            for filename in archive.namelist():
                with pymupdf.open(stream=archive.read(filename), filetype="pdf") as result:
                    assert result.page_count == 1
                    separate_text.append(result[0].get_text().strip())
            assert separate_text == ["Source page 1", "Source page 3"]

        single_page = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.split",
                "options": json.dumps({"ranges": "2", "split_mode": "pages"}),
            },
            files=_multipart("source.pdf", source, "application/pdf"),
        )
        assert single_page.status_code == 202
        assert process_one_job(settings)
        single_page_zip = client.get(f"/api/jobs/{single_page.json()['job_id']}/download")
        assert single_page_zip.headers["content-type"] == "application/zip"
        with ZipFile(BytesIO(single_page_zip.content)) as archive:
            assert archive.namelist() == ["source-page-2.pdf"]
            with pymupdf.open(stream=archive.read(archive.namelist()[0]), filetype="pdf") as result:
                assert [page.get_text().strip() for page in result] == ["Source page 2"]


def test_pdf_split_per_page_mode_limits_selected_pages(settings, pdf_bytes, monkeypatch):
    from i_love_open_converter import http_runtime as main

    monkeypatch.setattr(main, "inspect_pdf", lambda _path, _password=None: 1_001)
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.split",
                "options": json.dumps({"ranges": "1-1001", "split_mode": "pages"}),
            },
            files=_multipart("source.pdf", pdf_bytes, "application/pdf"),
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "page_limit_exceeded"


def test_validate_page_ranges_does_not_expand_large_ranges():
    from i_love_open_converter.pdf_ops import InvalidPdfError, validate_page_ranges

    assert validate_page_ranges("50000-100000,1-1000", 100_000) == [
        (49_999, 99_999),
        (0, 999),
    ]
    with pytest.raises(InvalidPdfError):
        validate_page_ranges("1-100000,100000", 100_000)


def test_pdf_range_validation_rotation_and_pdf_to_jpg(settings, pdf_bytes):
    with TestClient(create_app(settings)) as client:
        invalid = client.post(
            "/api/jobs",
            data={"operation": "pdf.split", "options": '{"ranges":"1-3"}'},
            files={"files": ("two.pdf", pdf_bytes, "application/pdf")},
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_options"

        duplicate_pdfs = client.post(
            "/api/jobs",
            data={"operation": "pdf.watermark", "options": '{"kind":"image"}'},
            files=[
                ("files", ("one.pdf", pdf_bytes, "application/pdf")),
                ("files", ("two.pdf", pdf_bytes, "application/pdf")),
            ],
        )
        assert duplicate_pdfs.status_code == 422
        assert duplicate_pdfs.json()["error"]["code"] == "too_many_files"

        overlapping = client.post(
            "/api/jobs",
            data={"operation": "pdf.split", "options": '{"ranges":"1-2,2"}'},
            files={"files": ("two.pdf", pdf_bytes, "application/pdf")},
        )
        assert overlapping.status_code == 422
        assert overlapping.json()["error"]["code"] == "invalid_options"

        rotated = client.post(
            "/api/jobs",
            data={"operation": "pdf.rotate", "options": '{"degrees":90}'},
            files={"files": ("two.pdf", pdf_bytes, "application/pdf")},
        )
        assert rotated.status_code == 202
        assert process_one_job(settings)
        rotated_pdf = client.get(f"/api/jobs/{rotated.json()['job_id']}/download")
        with pymupdf.open(stream=rotated_pdf.content, filetype="pdf") as document:
            assert [page.rotation for page in document] == [90, 90]

        rendered = client.post(
            "/api/jobs",
            data={"operation": "pdf.to_image", "options": "{}"},
            files={"files": ("two.pdf", pdf_bytes, "application/pdf")},
        )
        assert rendered.status_code == 202
        assert process_one_job(settings)
        images = client.get(f"/api/jobs/{rendered.json()['job_id']}/download")
        with ZipFile(BytesIO(images.content)) as archive:
            assert archive.namelist() == ["two-page-1.jpg", "two-page-2.jpg"]
            with Image.open(BytesIO(archive.read(archive.namelist()[0]))) as page_image:
                assert page_image.format == "JPEG"
                assert page_image.size == (500, 250)
                with pymupdf.open(stream=pdf_bytes, filetype="pdf") as source_document:
                    pixmap = source_document[0].get_pixmap(dpi=150, colorspace=pymupdf.csRGB)
                expected = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
                expected_buffer = BytesIO()
                expected.save(expected_buffer, format="JPEG", quality=85, optimize=True)
                with Image.open(BytesIO(expected_buffer.getvalue())) as expected_jpg:
                    assert quantization(page_image) == quantization(expected_jpg)

        compressed = client.post(
            "/api/jobs",
            data={"operation": "pdf.compress", "options": "{}"},
            files={"files": ("two.pdf", pdf_bytes, "application/pdf")},
        )
        assert compressed.status_code == 202
        assert process_one_job(settings)
        compressed_status = client.get(f"/api/jobs/{compressed.json()['job_id']}").json()
        assert compressed_status["input_size_bytes"] == len(pdf_bytes)
        compressed_pdf = client.get(compressed_status["download_url"])
        with pymupdf.open(stream=compressed_pdf.content, filetype="pdf") as document:
            assert document.page_count == 2


def test_static_images_become_a4_pdf_and_invalid_pdf_is_rejected(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={"operation": "image.to_pdf", "options": "{}"},
            files=[
                ("files", ("photo.jpg", jpeg_bytes, "image/jpeg")),
                ("files", ("second.jpg", jpeg_bytes, "image/jpeg")),
            ],
        )
        assert created.status_code == 202
        assert process_one_job(settings)
        output = client.get(f"/api/jobs/{created.json()['job_id']}/download")
        with pymupdf.open(stream=output.content, filetype="pdf") as document:
            assert document.page_count == 2
            assert document[0].rect.width == 842

        scanned = client.post(
            "/api/jobs",
            data={"operation": "image.to_pdf", "options": json.dumps({"rotations": [90, 0]})},
            files=[
                ("files", ("page-1.jpg", jpeg_bytes, "image/jpeg")),
                ("files", ("page-2.jpg", jpeg_bytes, "image/jpeg")),
            ],
        )
        assert scanned.status_code == 202
        assert process_one_job(settings)
        scan_pdf = client.get(f"/api/jobs/{scanned.json()['job_id']}/download")
        with pymupdf.open(stream=scan_pdf.content, filetype="pdf") as document:
            assert document[0].rect.width == 595
            assert document[1].rect.width == 842

        invalid_rotation = client.post(
            "/api/jobs",
            data={"operation": "image.to_pdf", "options": json.dumps({"rotations": [45]})},
            files={"files": ("page.jpg", jpeg_bytes, "image/jpeg")},
        )
        assert invalid_rotation.status_code == 422
        assert invalid_rotation.json()["error"]["code"] == "invalid_options"
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 2

        invalid = client.post(
            "/api/jobs",
            data={"operation": "pdf.rotate", "options": '{"degrees":90}'},
            files={"files": ("broken.pdf", b"not a pdf", "application/pdf")},
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_file"


def test_image_to_pdf_layout_presets_preserve_fit_and_defaults(settings, jpeg_bytes):
    wide = BytesIO()
    Image.new("RGB", (16, 12), (220, 30, 30)).save(wide, format="PNG", dpi=(72, 72))
    wide_bytes = wide.getvalue()

    small = BytesIO()
    Image.new("RGB", (10, 20), (30, 180, 30)).save(small, format="PNG", dpi=(72, 72))
    small_bytes = small.getvalue()

    huge = BytesIO()
    Image.new("RGB", (20_000, 1), (30, 30, 180)).save(huge, format="PNG")
    huge_bytes = huge.getvalue()

    def make_pdf(client, settings, entries, options):
        created = client.post(
            "/api/jobs",
            data={"operation": "image.to_pdf", "options": json.dumps(options)},
            files=[("files", entry) for entry in entries],
        )
        assert created.status_code == 202
        assert process_one_job(settings)
        return client.get(f"/api/jobs/{created.json()['job_id']}/download").content

    def submit(entries, options):
        return make_pdf(client, settings, entries, options)

    with TestClient(create_app(settings)) as client:
        omitted = submit([("wide.png", wide_bytes, "image/png")], {})
        explicit_defaults = submit(
            [("wide.png", wide_bytes, "image/png")],
            {"page_size": "a4", "orientation": "auto", "margin": "standard"},
        )
        with (
            pymupdf.open(stream=omitted, filetype="pdf") as old_default,
            pymupdf.open(stream=explicit_defaults, filetype="pdf") as explicit_default,
        ):
            assert tuple(old_default[0].rect) == pytest.approx(tuple(explicit_default[0].rect))
            assert tuple(_image_rect_on_page(old_default[0])) == pytest.approx(
                tuple(_image_rect_on_page(explicit_default[0]))
            )
            assert old_default[0].rect.width == 842
            assert old_default[0].rect.height == 595
            default_rect = _image_rect_on_page(old_default[0])
            assert default_rect.y0 == pytest.approx(28.35, abs=1e-3)
            assert default_rect.width / default_rect.height == pytest.approx(16 / 12)
            assert default_rect.x0 + default_rect.x1 == pytest.approx(old_default[0].rect.width)

        letter = submit(
            [("wide.png", wide_bytes, "image/png")],
            {"page_size": "letter", "orientation": "portrait", "margin": "none"},
        )
        with pymupdf.open(stream=letter, filetype="pdf") as document:
            page = document[0]
            rectangle = _image_rect_on_page(page)
            assert (page.rect.width, page.rect.height) == (612, 792)
            assert rectangle.width / rectangle.height == pytest.approx(16 / 12)
            assert rectangle.x0 + rectangle.x1 == pytest.approx(page.rect.width)
            assert rectangle.y0 + rectangle.y1 == pytest.approx(page.rect.height)

        image_pages = submit(
            [
                ("wide.png", wide_bytes, "image/png"),
                ("small.png", small_bytes, "image/png"),
            ],
            {
                "page_size": "image",
                "orientation": "auto",
                "margin": "standard",
                "rotations": [90, 0],
            },
        )
        with pymupdf.open(stream=image_pages, filetype="pdf") as document:
            assert document.page_count == 2
            first, second = document[0], document[1]
            assert (first.rect.width, first.rect.height) == pytest.approx((12, 16))
            assert (second.rect.width, second.rect.height) == pytest.approx((10, 20))
            for page in (first, second):
                rectangle = _image_rect_on_page(page)
                margin = min(28.35, min(page.rect.width, page.rect.height) / 4)
                assert rectangle.x0 >= margin - 1e-5
                assert rectangle.y0 >= margin - 1e-5
                assert rectangle.x1 <= page.rect.width - margin + 1e-5
                assert rectangle.y1 <= page.rect.height - margin + 1e-5
                assert rectangle.x0 + rectangle.x1 == pytest.approx(page.rect.width)
                assert rectangle.y0 + rectangle.y1 == pytest.approx(page.rect.height)
            first_rect = _image_rect_on_page(first)
            assert first_rect.width / first_rect.height == pytest.approx(12 / 16)
            second_rect = _image_rect_on_page(second)
            assert second_rect.width / second_rect.height == pytest.approx(10 / 20)

        forced_image_orientation = submit(
            [("wide.png", wide_bytes, "image/png")],
            {"page_size": "image", "orientation": "portrait", "margin": "none"},
        )
        with pymupdf.open(stream=forced_image_orientation, filetype="pdf") as document:
            page = document[0]
            rectangle = _image_rect_on_page(page)
            assert (page.rect.width, page.rect.height) == pytest.approx((12, 16))
            assert rectangle.width / rectangle.height == pytest.approx(16 / 12)
            assert rectangle.x0 + rectangle.x1 == pytest.approx(page.rect.width)
            assert rectangle.y0 + rectangle.y1 == pytest.approx(page.rect.height)

        capped = submit(
            [("panorama.png", huge_bytes, "image/png")],
            {"page_size": "image", "orientation": "auto", "margin": "none"},
        )
        with pymupdf.open(stream=capped, filetype="pdf") as document:
            page = document[0]
            rectangle = _image_rect_on_page(page)
            assert max(page.rect.width, page.rect.height) == pytest.approx(14_400)
            assert min(page.rect.width, page.rect.height) == pytest.approx(3)
            assert rectangle.width / rectangle.height == pytest.approx(20_000)
            assert rectangle.x0 + rectangle.x1 == pytest.approx(page.rect.width)
            assert rectangle.y0 + rectangle.y1 == pytest.approx(page.rect.height)


def test_image_to_pdf_rejects_invalid_layout_options_before_queueing(settings, jpeg_bytes):
    invalid_options = [
        {"page_size": "custom"},
        {"page_size": None},
        {"orientation": 0},
        {"margin": "bleed"},
        {"unknown": True},
    ]
    with TestClient(create_app(settings)) as client:
        for options in invalid_options:
            response = client.post(
                "/api/jobs",
                data={"operation": "image.to_pdf", "options": json.dumps(options)},
                files=_multipart("page.jpg", jpeg_bytes),
            )
            assert response.status_code == 422
            assert response.json()["error"]["code"] == "invalid_options"
        with sqlite3.connect(settings.database_path) as connection:
            assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_scan_to_pdf_page_is_available(settings):
    with TestClient(create_app(settings)) as client:
        page = client.get("/tools/scan-to-pdf")
    assert page.status_code == 200
    assert 'capture="environment"' in page.text
    assert 'data-en="Scan to PDF"' in page.text


def test_pdf_summary_is_extractive_ordered_and_limited_to_twelve_sentences(settings):
    document = pymupdf.open()
    page = document.new_page()
    source_sentences = [
        "Ocean currents influence seasonal temperatures along the coast, report 0.",
        "Local libraries support neighborhood literacy programs, report 1.",
        "Ancient pottery offers clues about trade routes, report 2.",
        *[
            f"Renewable energy policy supports clean power and stable communities, report {index}."
            for index in range(3, 15)
        ],
    ]
    for index, sentence in enumerate(source_sentences):
        page.insert_text((40, 50 + index * 15), sentence, fontsize=8)
    pdf_bytes = document.tobytes()
    document.close()

    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={"operation": "pdf.summary", "options": "{}"},
            files={"files": ("report.pdf", pdf_bytes, "application/pdf")},
        )
        assert created.status_code == 202
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()
        assert status["state"] == "succeeded"
        response = client.get(status["download_url"])

    assert response.headers["content-type"] == "text/plain; charset=utf-8"
    summary_text = response.content.decode("utf-8").replace("\r\n", "\n")
    summary_sentences = [sentence.strip() for sentence in summary_text.split("\n\n")[1:]]
    assert len(summary_sentences) == 12
    assert all(sentence in source_sentences for sentence in summary_sentences), summary_sentences
    assert all("Renewable energy policy" in sentence for sentence in summary_sentences)
    indexes = [source_sentences.index(sentence) for sentence in summary_sentences]
    assert indexes == sorted(indexes)


def test_pdf_summary_reports_scanned_pdf_without_output(settings):
    document = pymupdf.open()
    document.new_page()
    pdf_bytes = document.tobytes()
    document.close()

    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={"operation": "pdf.summary", "options": "{}"},
            files={"files": ("scan.pdf", pdf_bytes, "application/pdf")},
        )
        assert created.status_code == 202
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()

    assert status["state"] == "failed"
    assert status["error"]["code"] == "summary_no_text"
    assert "download_url" not in status


def test_pdf_summary_rejects_more_than_one_hundred_pages(settings):
    document = pymupdf.open()
    for _ in range(101):
        document.new_page()
    pdf_bytes = document.tobytes()
    document.close()

    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.summary", "options": "{}"},
            files={"files": ("large.pdf", pdf_bytes, "application/pdf")},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "summary_too_large"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_pdf_summary_fails_above_sentence_limit_without_output(settings, monkeypatch):
    from i_love_open_converter import pdf_ops

    monkeypatch.setattr(pdf_ops, "MAX_SUMMARY_SENTENCES", 1)
    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((40, 60), "First source sentence. Second source sentence.")
    pdf_bytes = document.tobytes()
    document.close()

    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={"operation": "pdf.summary", "options": "{}"},
            files={"files": ("many-sentences.pdf", pdf_bytes, "application/pdf")},
        )
        assert created.status_code == 202
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()

    assert status["state"] == "failed"
    assert status["error"]["code"] == "summary_too_large"
    assert "download_url" not in status


def _translation_pdf_bytes(page_count=2):
    document = pymupdf.open()
    for number in range(page_count):
        page = document.new_page(width=300 + number * 20, height=400 + number * 20)
        if number == 0:
            page.insert_text((40, 60), "A source sentence for translation.")
    result = document.tobytes()
    document.close()
    return result


def test_pdf_translation_requires_supported_direction_and_exposes_page(settings, pdf_bytes):
    with TestClient(create_app(settings)) as client:
        page = client.get("/tools/pdf-translate")
        assert page.status_code == 200
        assert "pdf-translate.js" in page.text
        requests = [
            ("{}", [("document.pdf", pdf_bytes, "application/pdf")], 422),
            (
                json.dumps({"from": "fr", "to": "en"}),
                [("document.pdf", pdf_bytes, "application/pdf")],
                422,
            ),
            (
                json.dumps({"from": "pt-BR", "to": "en"}),
                [
                    ("one.pdf", pdf_bytes, "application/pdf"),
                    ("two.pdf", pdf_bytes, "application/pdf"),
                ],
                422,
            ),
            (
                json.dumps({"from": "pt-BR", "to": "en"}),
                [("document.txt", b"not a PDF", "text/plain")],
                415,
            ),
            (
                json.dumps({"from": "pt-BR", "to": "en"}),
                [("malformed.pdf", b"not a valid PDF", "application/pdf")],
                422,
            ),
            (
                json.dumps({"from": "pt-BR", "to": "en"}),
                [("too-many-pages.pdf", _translation_pdf_bytes(101), "application/pdf")],
                422,
            ),
        ]
        for options, files, expected_status in requests:
            rejected = client.post(
                "/api/jobs",
                data={"operation": "pdf.translate", "options": options},
                files=[("files", item) for item in files],
            )
            assert rejected.status_code == expected_status, rejected.json()
            with sqlite3.connect(settings.database_path) as connection:
                assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_pdf_translation_job_returns_text_pdf_download(settings, monkeypatch):
    from i_love_open_converter import pdf_translation

    monkeypatch.setattr(
        pdf_translation,
        "_translate_text",
        lambda text, source, target: f"Translated: {text}",
    )
    with TestClient(create_app(settings)) as client:
        created = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.translate",
                "options": json.dumps({"from": "en", "to": "pt-BR"}),
            },
            files={"files": ("document.pdf", _translation_pdf_bytes(), "application/pdf")},
        )
        assert created.status_code == 202
        assert process_one_job(settings)
        status = client.get(created.json()["status_url"]).json()
        assert status["state"] == "succeeded", status
        download = client.get(status["download_url"])
        assert download.status_code == 200
        assert download.headers["content-type"].startswith("application/pdf")
    with pymupdf.open(stream=download.content, filetype="pdf") as translated:
        assert translated.page_count == 2
        assert translated[0].get_text().replace("\u00a0", " ").startswith("Translated: ")
        assert translated[1].get_text().strip() == ""
        assert [page.rect.width for page in translated] == [300, 320]


def test_pdf_translation_fails_without_models_and_has_no_download(settings, monkeypatch, tmp_path):
    from i_love_open_converter import pdf_translation

    pdf_translation._load_direction.cache_clear()
    monkeypatch.setenv("TRANSLATION_MODEL_DIR", str(tmp_path / "missing-models"))
    try:
        with TestClient(create_app(settings)) as client:
            created = client.post(
                "/api/jobs",
                data={
                    "operation": "pdf.translate",
                    "options": json.dumps({"from": "en", "to": "pt-BR"}),
                },
                files={"files": ("document.pdf", _translation_pdf_bytes(), "application/pdf")},
            )
            assert created.status_code == 202
            assert process_one_job(settings)
            status = client.get(created.json()["status_url"]).json()
            assert status["state"] == "failed"
            assert status["error"]["code"] == "translation_unavailable"
            assert "download_url" not in status
            assert not (settings.jobs_dir / created.json()["job_id"] / "output").exists()
    finally:
        pdf_translation._load_direction.cache_clear()


def test_pdf_text_watermark_and_page_numbers_apply_to_every_page(settings, pdf_bytes):
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as source_document:
        original_sizes = [page.rect for page in source_document]
    with TestClient(create_app(settings)) as client:
        watermarked = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.watermark",
                "options": json.dumps(
                    {
                        "kind": "text",
                        "text": "CONFIDENTIAL",
                        "position": "center",
                        "opacity": 0.4,
                        "font": "helv",
                        "font_size": 24,
                        "color": "#808080",
                    }
                ),
            },
            files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
        )
        assert watermarked.status_code == 202
        assert process_one_job(settings)
        status = client.get(watermarked.json()["status_url"])
        assert status.json()["state"] == "succeeded", status.json()
        watermarked_pdf = client.get(f"/api/jobs/{watermarked.json()['job_id']}/download")
        with pymupdf.open(stream=watermarked_pdf.content, filetype="pdf") as document:
            assert document.page_count == 2
            assert all("CONFIDENTIAL" in page.get_text() for page in document)
            assert all(
                f"Test page {index}" in page.get_text() for index, page in enumerate(document, 1)
            )
            assert [page.rect for page in document] == original_sizes
            for page in document:
                blocks = page.get_text("dict")["blocks"]
                spans = [
                    span
                    for block in blocks
                    for line in block.get("lines", [])
                    for span in line["spans"]
                ]
                watermark = next(span for span in spans if "CONFIDENTIAL" in span["text"])
                assert watermark["font"] == "Helvetica"
                assert watermark["size"] == pytest.approx(24)
                assert watermark["color"] == int("808080", 16)
                x0, y0, x1, y1 = watermark["bbox"]
                assert (x0 + x1) / 2 == pytest.approx(page.rect.width / 2, abs=12)
                assert (y0 + y1) / 2 == pytest.approx(page.rect.height / 2, abs=30)
                trace = page.get_texttrace()
                assert any(item.get("opacity") == pytest.approx(0.4) for item in trace)

        numbered = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.page_numbers",
                "options": json.dumps(
                    {
                        "position": "bottom_right",
                        "format": "page_number_total",
                        "start": 5,
                        "font": "helv",
                        "font_size": 12,
                        "color": "#000000",
                        "language": "en",
                    }
                ),
            },
            files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
        )
        assert numbered.status_code == 202
        assert process_one_job(settings)
        numbered_pdf = client.get(f"/api/jobs/{numbered.json()['job_id']}/download")
        with pymupdf.open(stream=numbered_pdf.content, filetype="pdf") as document:
            extracted = [page.get_text() for page in document]
            assert all(
                f"Test page {index}" in text for index, text in enumerate(extracted, start=1)
            )
            normalized = [" ".join(text.split()) for text in extracted]
            assert all(f"Page {index + 5} of 2" in text for index, text in enumerate(normalized))


def test_pdf_page_number_formats_and_ptbr_translation(settings, pdf_bytes):
    cases = [
        ({"format": "number", "start": 7, "language": "en"}, "7", "8"),
        ({"format": "number_total", "start": 3, "language": "en"}, "3 / 2", "4 / 2"),
        (
            {"format": "page_number_total", "start": 4, "language": "pt-BR"},
            "Página 4 de 2",
            "Página 5 de 2",
        ),
    ]
    with TestClient(create_app(settings)) as client:
        for options, first, second in cases:
            options.update(position="bottom_center", font="helv", font_size=12, color="#000000")
            submitted = client.post(
                "/api/jobs",
                data={"operation": "pdf.page_numbers", "options": json.dumps(options)},
                files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
            )
            assert submitted.status_code == 202
            assert process_one_job(settings)
            result = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")
            with pymupdf.open(stream=result.content, filetype="pdf") as document:
                pages = [" ".join(page.get_text().split()) for page in document]
                assert first in pages[0]
                assert second in pages[1]


@pytest.mark.parametrize(
    ("selection", "expected_numbers"),
    [
        ({"page_selection": "range", "range_start": 2, "range_end": 2, "start": 7}, [None, "7"]),
        ({"page_selection": "skip_first", "skip_first": 1, "start": 9}, [None, "9"]),
        ({"start": 4}, ["4", "5"]),
    ],
)
def test_pdf_page_number_selection_and_printed_sequence(
    settings, pdf_bytes, selection, expected_numbers
):
    options = {
        **selection,
        "position": "bottom_center",
        "format": "number",
        "font": "helv",
        "font_size": 12,
        "color": "#000000",
        "language": "en",
    }
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.page_numbers", "options": json.dumps(options)},
            files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")

    with pymupdf.open(stream=result.content, filetype="pdf") as document:
        assert document.page_count == 2
        for page, expected in zip(document, expected_numbers, strict=True):
            spans = [
                span["text"].strip()
                for block in page.get_text("dict")["blocks"]
                for line in block.get("lines", [])
                for span in line["spans"]
            ]
            if expected is None:
                assert "7" not in spans and "9" not in spans
            else:
                assert expected in spans


def test_pdf_page_numbers_alternate_positions_on_facing_pages(settings, pdf_bytes):
    options = {
        "position": "bottom_center",
        "format": "number_total",
        "start": 30,
        "font": "helv",
        "font_size": 12,
        "color": "#000000",
        "language": "en",
        "facing_pages": True,
    }
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "pdf.page_numbers", "options": json.dumps(options)},
            files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
        )
        assert submitted.status_code == 202
        assert process_one_job(settings)
        result = client.get(f"/api/jobs/{submitted.json()['job_id']}/download")

    with pymupdf.open(stream=result.content, filetype="pdf") as document:
        spans = []
        for page in document:
            spans.append(
                next(
                    span
                    for block in page.get_text("dict")["blocks"]
                    for line in block.get("lines", [])
                    for span in line["spans"]
                    if span["text"].strip() in {"30 / 2", "31 / 2"}
                )
            )
        assert spans[0]["text"].strip() == "30 / 2"
        assert spans[1]["text"].strip() == "31 / 2"
        assert sum(spans[0]["bbox"][::2]) / 2 > document[0].rect.width / 2
        assert sum(spans[1]["bbox"][::2]) / 2 < document[1].rect.width / 2


@pytest.mark.parametrize(
    ("options", "expected_code"),
    [
        ({"page_selection": "range", "range_start": 2, "range_end": 1}, "invalid_page_range"),
        ({"page_selection": "range", "range_start": "²", "range_end": 2}, "invalid_page_range"),
        (
            {"page_selection": "range", "range_start": 1, "range_end": "9" * 5000},
            "invalid_page_range",
        ),
        ({"page_selection": "range", "range_start": 1, "range_end": 3}, "page_range_out_of_bounds"),
        ({"page_selection": "skip_first", "skip_first": 2}, "page_range_out_of_bounds"),
        ({"page_selection": "skip_first", "skip_first": "²"}, "invalid_page_selection"),
        ({"page_selection": "all", "facing_pages": "true"}, "invalid_page_selection"),
    ],
)
def test_pdf_page_numbers_reject_invalid_or_out_of_bounds_selection(
    settings, pdf_bytes, options, expected_code
):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.page_numbers", "options": json.dumps(options)},
            files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == expected_code
    if expected_code == "page_range_out_of_bounds":
        assert response.json()["error"]["page_count"] == 2
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_pdf_page_numbers_rejects_json_integer_beyond_parser_limit(settings, pdf_bytes):
    options = '{"page_selection":"range","range_start":1,"range_end":' + "9" * 5000 + "}"
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "pdf.page_numbers", "options": options},
            files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
        )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


@pytest.mark.parametrize(
    "operation,options",
    [
        ("pdf.watermark", {"kind": "text", "text": "   "}),
        ("pdf.watermark", {"kind": "text", "text": "ok", "position": "middle"}),
        ("pdf.watermark", {"kind": "text", "text": "ok", "opacity": 0}),
        ("pdf.watermark", {"kind": "text", "text": "ok", "font": "comic"}),
        ("pdf.watermark", {"kind": "text", "text": "ok", "font_size": 7}),
        ("pdf.watermark", {"kind": "text", "text": "ok", "color": "red"}),
        ("pdf.page_numbers", {"position": "middle", "format": "number"}),
        ("pdf.page_numbers", {"position": "bottom_center", "format": "unknown"}),
        ("pdf.page_numbers", {"position": "bottom_center", "format": "number", "start": 0}),
        ("pdf.page_numbers", {"position": "bottom_center", "format": "number", "start": "²"}),
        (
            "pdf.page_numbers",
            {"position": "bottom_center", "format": "number", "font_size": "9" * 5000},
        ),
        ("pdf.page_numbers", {"position": "bottom_center", "format": "number", "font": "comic"}),
        ("pdf.page_numbers", {"position": "bottom_center", "format": "number", "font_size": 49}),
        ("pdf.page_numbers", {"position": "bottom_center", "format": "number", "language": "fr"}),
    ],
)
def test_pdf_operations_reject_invalid_option_ranges(settings, pdf_bytes, operation, options):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": operation, "options": json.dumps(options)},
            files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
        )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_options"


def test_pdf_image_watermark_preserves_page_count_and_rejects_invalid_options(settings, pdf_bytes):
    watermark_buffer = BytesIO()
    Image.new("RGBA", (12, 8), (240, 40, 60, 180)).save(watermark_buffer, format="PNG")
    with TestClient(create_app(settings)) as client:
        watermarked = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.watermark",
                "options": json.dumps(
                    {
                        "kind": "image",
                        "position": "bottom_right",
                        "opacity": 0.5,
                    }
                ),
            },
            files=[
                ("files", ("document.pdf", pdf_bytes, "application/pdf")),
                ("files", ("stamp.png", watermark_buffer.getvalue(), "image/png")),
            ],
        )
        assert watermarked.status_code == 202
        assert process_one_job(settings)
        output = client.get(f"/api/jobs/{watermarked.json()['job_id']}/download")
        with pymupdf.open(stream=output.content, filetype="pdf") as document:
            assert document.page_count == 2
            for page in document:
                images = page.get_images(full=True)
                assert images
                assert all(image[1] > 0 for image in images)
                mask = document.extract_image(images[0][1])["image"]
                with Image.open(BytesIO(mask)) as alpha_mask:
                    assert gray_extrema(alpha_mask.convert("L"))[1] <= 90

        invalid = client.post(
            "/api/jobs",
            data={
                "operation": "pdf.page_numbers",
                "options": '{"color":"red"}',
            },
            files={"files": ("document.pdf", pdf_bytes, "application/pdf")},
        )
        assert invalid.status_code == 422
        assert invalid.json()["error"]["code"] == "invalid_options"


def test_interrupted_processing_job_is_requeued_and_partial_output_removed(settings, jpeg_bytes):
    with TestClient(create_app(settings)) as client:
        submitted = client.post(
            "/api/jobs",
            data={"operation": "image.convert", "options": '{"format":"PNG"}'},
            files=_multipart("photo.jpg", jpeg_bytes),
        )
    job_id = submitted.json()["job_id"]
    assert require_job(claim_next_job(settings.database_path))["id"] == job_id
    output_dir = settings.jobs_dir / job_id / "output"
    output_dir.mkdir()
    (output_dir / "partial.bin").write_bytes(b"partial")

    assert recover_interrupted_jobs(settings) == 1
    assert not output_dir.exists()
    with TestClient(create_app(settings)) as client:
        assert client.get(f"/api/jobs/{job_id}").json()["state"] == "queued"
        assert process_one_job(settings)
        assert client.get(f"/api/jobs/{job_id}/download").status_code == 200
        assert not (settings.jobs_dir / job_id / "input").exists()


@pytest.mark.parametrize("output_format", ["PNG", "JPEG", "WEBP"])
def test_svg_conversion_job_is_queued_with_bounded_dimensions(settings, output_format):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 480"/>'
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.from_svg", "options": json.dumps({"format": output_format})},
            files={"files": ("drawing.svg", svg, "image/svg+xml")},
        )
        assert response.status_code == 202
        from i_love_open_converter.database import get_job

        job = require_job(get_job(settings.database_path, response.json()["job_id"]))
        assert job["state"] == "queued"
        assert job["options"]["format"] == output_format
        assert (job["options"]["width"], job["options"]["height"]) == (640, 480)


@pytest.mark.parametrize(
    "filename,content,options,status,error_code",
    [
        (
            "drawing.png",
            b'<svg xmlns="http://www.w3.org/2000/svg"/>',
            {"format": "PNG"},
            415,
            "unsupported_format",
        ),
        (
            "drawing.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>',
            {"format": "PNG"},
            422,
            "invalid_file",
        ),
        (
            "drawing.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"/>',
            {"format": "BMP"},
            422,
            "invalid_options",
        ),
        (
            "drawing.svg",
            b'<svg xmlns="http://www.w3.org/2000/svg"/>',
            {"format": "PNG", "width": 1},
            422,
            "invalid_options",
        ),
    ],
)
def test_svg_conversion_rejects_invalid_request_before_queue(
    settings, filename, content, options, status, error_code
):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.from_svg", "options": json.dumps(options)},
            files={"files": (filename, content, "image/svg+xml")},
        )
    assert response.status_code == status
    assert response.json()["error"]["code"] == error_code


def test_svg_missing_upload_is_rejected_before_queue(settings):
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            files=[
                ("operation", (None, "image.from_svg")),
                ("options", (None, '{"format":"PNG"}')),
            ],
        )
    assert response.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_svg_multiple_uploads_are_rejected_before_queue(settings):
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"/>'
    with TestClient(create_app(settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.from_svg", "options": '{"format":"PNG"}'},
            files=[
                ("files", ("first.svg", svg, "image/svg+xml")),
                ("files", ("second.svg", svg, "image/svg+xml")),
            ],
        )
    assert response.status_code == 422
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0


def test_svg_over_ten_mib_is_rejected_before_queue(settings):
    large_settings = replace(settings, max_file_size_mb=20, max_total_upload_mb=22)
    oversized = b" " * (10 * 1024 * 1024 + 1)
    with TestClient(create_app(large_settings)) as client:
        response = client.post(
            "/api/jobs",
            data={"operation": "image.from_svg", "options": '{"format":"PNG"}'},
            files={"files": ("drawing.svg", oversized, "image/svg+xml")},
        )
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "file_too_large"
    with sqlite3.connect(settings.database_path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM conversion_jobs").fetchone()[0] == 0
