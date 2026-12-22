from __future__ import annotations

import gzip
import hashlib
import io
import json
import re
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from i_love_open_converter.main import SUPPORTED_OPERATIONS  # noqa: E402
from scripts.report_oci_image_size import (  # noqa: E402
    OCIReportError,
    measure_oci_image,
    render_markdown,
)


def _descriptor(content: bytes, media_type: str) -> dict[str, object]:
    return {
        "mediaType": media_type,
        "digest": f"sha256:{hashlib.sha256(content).hexdigest()}",
        "size": len(content),
    }


def _write_oci_export(
    path: Path,
    *,
    architecture: str = "amd64",
    layer_media_type: str = "application/vnd.oci.image.layer.v1.tar+gzip",
    layer_content: bytes = b"rootfs bytes",
    omit_layer_blob: bool = False,
    include_platform: bool = True,
    include_attestation: bool = False,
    nested_index: bool = False,
) -> tuple[int, int, int]:
    layer_blob = (
        gzip.compress(layer_content, mtime=0)
        if layer_media_type.endswith("+gzip")
        else layer_content
    )
    layer_descriptor = _descriptor(layer_blob, layer_media_type)
    config_bytes = json.dumps(
        {"architecture": architecture, "os": "linux", "rootfs": {"type": "layers"}}
    ).encode()
    config_descriptor = _descriptor(config_bytes, "application/vnd.oci.image.config.v1+json")
    manifest_bytes = json.dumps(
        {
            "schemaVersion": 2,
            "mediaType": "application/vnd.oci.image.manifest.v1+json",
            "config": config_descriptor,
            "layers": [layer_descriptor],
        }
    ).encode()
    manifest_descriptor = _descriptor(manifest_bytes, "application/vnd.oci.image.manifest.v1+json")
    image_index_descriptor = dict(manifest_descriptor)
    if include_platform:
        image_index_descriptor["platform"] = {
            "os": "linux",
            "architecture": architecture,
        }
    index_manifests = [image_index_descriptor]
    if include_attestation:
        attestation_descriptor = _descriptor(
            b"attestation", "application/vnd.oci.image.manifest.v1+json"
        )
        index_manifests.append(
            {
                **attestation_descriptor,
                "annotations": {"vnd.docker.reference.type": "attestation-manifest"},
                "platform": {"os": "unknown", "architecture": "unknown"},
            }
        )
    blobs = {
        f"blobs/sha256/{hashlib.sha256(config_bytes).hexdigest()}": config_bytes,
        f"blobs/sha256/{hashlib.sha256(manifest_bytes).hexdigest()}": manifest_bytes,
    }
    if nested_index:
        nested_index_bytes = json.dumps({"schemaVersion": 2, "manifests": index_manifests}).encode()
        nested_index_descriptor = _descriptor(
            nested_index_bytes, "application/vnd.oci.image.index.v1+json"
        )
        blobs[f"blobs/sha256/{hashlib.sha256(nested_index_bytes).hexdigest()}"] = nested_index_bytes
        index_manifests = [nested_index_descriptor]
    index = {"schemaVersion": 2, "manifests": index_manifests}
    if not omit_layer_blob:
        blobs[f"blobs/sha256/{hashlib.sha256(layer_blob).hexdigest()}"] = layer_blob

    with tarfile.open(path, "w") as archive:
        for name, content in {
            "index.json": json.dumps(index).encode(),
            **blobs,
        }.items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            archive.addfile(member, io.BytesIO(content))
    return len(layer_blob), len(config_bytes), len(manifest_bytes)


def test_measure_oci_image_reports_compressed_and_unpacked_bytes(tmp_path):
    oci_tar = tmp_path / "image.oci.tar"
    compressed_layer, config_size, manifest_size = _write_oci_export(oci_tar)

    report = measure_oci_image(oci_tar, "linux/amd64", build_export_seconds=42)

    assert report["compressed_layer_bytes"] == compressed_layer
    assert report["config_bytes"] == config_size
    assert report["manifest_bytes"] == manifest_size
    assert report["compressed_oci_payload_bytes"] == (
        compressed_layer + config_size + manifest_size
    )
    assert report["unpacked_layer_bytes"] == len(b"rootfs bytes")
    assert report["build_and_export_seconds"] == 42
    assert "outer tar framing" in report["method"]
    assert "linux/amd64" in render_markdown(report)


def test_measure_oci_image_uses_config_platform_when_index_has_attestation(tmp_path):
    oci_tar = tmp_path / "image.oci.tar"
    _write_oci_export(
        oci_tar,
        include_platform=False,
        include_attestation=True,
        nested_index=True,
    )

    report = measure_oci_image(oci_tar, "linux/amd64")

    assert report["architecture"] == "amd64"
    assert report["unpacked_layer_bytes"] == len(b"rootfs bytes")


def test_measure_oci_image_counts_uncompressed_layer_descriptor(tmp_path):
    oci_tar = tmp_path / "image.oci.tar"
    _write_oci_export(
        oci_tar,
        layer_media_type="application/vnd.oci.image.layer.v1.tar",
        layer_content=b"uncompressed layer",
    )

    report = measure_oci_image(oci_tar, "linux/amd64")

    assert report["unpacked_layer_bytes"] == len(b"uncompressed layer")
    assert report["unpacked_unavailable_reasons"] == []


def test_measure_oci_image_marks_unknown_compression_unavailable(tmp_path):
    oci_tar = tmp_path / "image.oci.tar"
    _write_oci_export(
        oci_tar,
        layer_media_type="application/vnd.oci.image.layer.v1.tar+zstd",
        layer_content=b"zstd is not decoded by the standard library",
    )

    report = measure_oci_image(oci_tar, "linux/amd64")

    assert report["unpacked_layer_bytes"] is None
    assert report["unpacked_unavailable_reasons"] == [
        "unsupported layer media type: application/vnd.oci.image.layer.v1.tar+zstd"
    ]
    assert "Unavailable" in render_markdown(report)


def test_measure_oci_image_requires_requested_architecture(tmp_path):
    oci_tar = tmp_path / "image.oci.tar"
    _write_oci_export(oci_tar, architecture="arm64")

    with pytest.raises(OCIReportError, match="found 0"):
        measure_oci_image(oci_tar, "linux/amd64")


def test_measure_oci_image_rejects_missing_layer_blob(tmp_path):
    oci_tar = tmp_path / "image.oci.tar"
    _write_oci_export(oci_tar, omit_layer_blob=True)

    with pytest.raises(OCIReportError, match="missing the layer 0 blob"):
        measure_oci_image(oci_tar, "linux/amd64")


def test_measure_oci_image_rejects_invalid_archive(tmp_path):
    oci_tar = tmp_path / "invalid.oci.tar"
    oci_tar.write_bytes(b"not a tar archive")

    with pytest.raises(OCIReportError, match="cannot open OCI export"):
        measure_oci_image(oci_tar, "linux/amd64")


def test_feature_matrix_lists_every_supported_operation():
    matrix = ROOT / "docs/architecture/feature-profile-matrix.md"
    content = matrix.read_text(encoding="utf-8")
    section = content.split("## Candidate capability packs", maxsplit=1)[1].split(
        "\nThe common application", maxsplit=1
    )[0]
    documented_operations = set(re.findall(r"`((?:image|pdf|html|office)\.[a-z0-9_]+)`", section))

    assert documented_operations == SUPPORTED_OPERATIONS
