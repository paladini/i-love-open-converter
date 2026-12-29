from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.report_registry_image_size import (  # noqa: E402
    RegistryReportError,
    _image_descriptors,
    build_release_report,
    render_markdown,
)


def _descriptor(content: bytes, media_type: str) -> dict[str, object]:
    return {
        "mediaType": media_type,
        "digest": f"sha256:{hashlib.sha256(content).hexdigest()}",
        "size": len(content),
    }


def _registry_fixture(*, registries: tuple[str, ...] = ("ghcr",), version: str = "1.7.0"):
    responses: dict[str, str] = {}
    expected: dict[tuple[str, str, str], int] = {}

    for registry in registries:
        image = "ghcr.io/example/converter" if registry == "ghcr" else "docker.io/example/converter"
        profiles = ["full", "images", "pdf"]
        if version != "1.7.0":
            profiles.append("essentials")
        for profile in profiles:
            tag = f"{version}-{profile}"
            descriptors = []
            for architecture in ("amd64", "arm64"):
                layer_bytes = f"layer-{registry}-{profile}-{architecture}".encode()
                config_bytes = f"config-{registry}-{profile}-{architecture}".encode()
                layer = _descriptor(layer_bytes, "application/vnd.oci.image.layer.v1.tar+gzip")
                config = _descriptor(config_bytes, "application/vnd.oci.image.config.v1+json")
                manifest_bytes = json.dumps(
                    {
                        "schemaVersion": 2,
                        "mediaType": "application/vnd.oci.image.manifest.v1+json",
                        "config": config,
                        "layers": [layer],
                    },
                    sort_keys=True,
                ).encode()
                manifest_descriptor = _descriptor(
                    manifest_bytes, "application/vnd.oci.image.manifest.v1+json"
                )
                manifest_descriptor["platform"] = {
                    "os": "linux",
                    "architecture": architecture,
                }
                descriptors.append(manifest_descriptor)
                responses[f"{image}@{manifest_descriptor['digest']}"] = manifest_bytes.decode()
                expected[(registry, profile, architecture)] = (
                    len(manifest_bytes) + len(config_bytes) + len(layer_bytes)
                )

            index = {
                "schemaVersion": 2,
                "mediaType": "application/vnd.oci.image.index.v1+json",
                "manifests": descriptors,
            }
            responses[f"{image}:{tag}"] = json.dumps(index)

    def inspect_raw(reference: str) -> str:
        try:
            return responses[reference]
        except KeyError as exc:
            raise AssertionError(f"unexpected registry inspection: {reference}") from exc

    return inspect_raw, expected


def test_build_release_report_measures_three_profiles_and_two_architectures():
    inspect_raw, expected = _registry_fixture()

    report = build_release_report("ghcr.io/example/converter", "1.7.0", inspect_raw=inspect_raw)

    assert report["schema_version"] == 1
    assert report["profiles"] == ["full", "images", "pdf"]
    assert len(report["measurements"]) == 6
    measured = {
        (item["registry"], item["profile"], item["architecture"]): item
        for item in report["measurements"]
    }
    for key, size in expected.items():
        assert measured[key]["compressed_oci_payload_bytes"] == size
        assert measured[key]["image_tag"] == f"1.7.0-{key[1]}"
        assert measured[key]["unpacked_layer_bytes"] is None

    assert measured[("ghcr", "full", "amd64")]["baseline"] == {
        "version": "1.6.2",
        "compressed_oci_payload_bytes": 973_634_978,
    }
    assert measured[("ghcr", "full", "arm64")]["baseline"] == {
        "version": "1.6.2",
        "compressed_oci_payload_bytes": 908_273_414,
    }
    for profile in ("images", "pdf"):
        for architecture in ("amd64", "arm64"):
            assert measured[("ghcr", profile, architecture)]["baseline"] is None
            assert (
                measured[("ghcr", profile, architecture)]["compressed_oci_payload_delta_bytes"]
                is None
            )


@pytest.mark.parametrize("version", ["1.9.0", "1.10.0", "2.0.0"])
def test_essentials_release_reports_both_platforms_and_registries(version):
    inspect_raw, _ = _registry_fixture(registries=("ghcr", "dockerhub"), version=version)
    report = build_release_report(
        "ghcr.io/example/converter", version, "docker.io/example/converter", inspect_raw=inspect_raw
    )
    assert report["profiles"] == ["full", "images", "pdf", "essentials"]
    assert len(report["measurements"]) == 16
    assert f"`{version}-essentials`" in render_markdown(report)


def test_build_release_report_includes_docker_hub_when_supplied():
    inspect_raw, _ = _registry_fixture(registries=("ghcr", "dockerhub"))

    report = build_release_report(
        "ghcr.io/example/converter",
        "1.7.0",
        "docker.io/example/converter",
        inspect_raw=inspect_raw,
    )

    assert report["registries"] == {
        "ghcr": "ghcr.io/example/converter",
        "dockerhub": "docker.io/example/converter",
    }
    assert len(report["measurements"]) == 12
    assert {item["registry"] for item in report["measurements"]} == {"ghcr", "dockerhub"}


def test_render_markdown_names_platform_tags_and_baseline_status():
    inspect_raw, _ = _registry_fixture()
    report = build_release_report("ghcr.io/example/converter", "1.7.0", inspect_raw=inspect_raw)

    markdown = render_markdown(report)

    assert "Release profile image manifest and size summary" in markdown
    assert "`linux/amd64`" in markdown
    assert "`1.7.0-images`" in markdown
    assert "No profile baseline" in markdown
    assert "Unpacked layer bytes: **Unavailable**" in markdown


def test_image_index_requires_exactly_both_supported_platforms():
    index = {
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [
            {
                **_descriptor(b"amd64", "application/vnd.oci.image.manifest.v1+json"),
                "platform": {"os": "linux", "architecture": "amd64"},
            }
        ],
    }

    with pytest.raises(RegistryReportError, match="exactly linux/amd64 and linux/arm64"):
        _image_descriptors(index, "ghcr.io/example/converter:1.7.0-full")


def test_image_index_rejects_duplicate_architecture():
    index = {
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [
            {
                **_descriptor(
                    f"manifest-{number}".encode(), "application/vnd.oci.image.manifest.v1+json"
                ),
                "platform": {"os": "linux", "architecture": "amd64"},
            }
            for number in (1, 2)
        ],
    }

    with pytest.raises(RegistryReportError, match="duplicate linux/amd64"):
        _image_descriptors(index, "ghcr.io/example/converter:1.7.0-full")


def test_image_index_rejects_unsupported_platform():
    index = {
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [
            {
                **_descriptor(b"amd64", "application/vnd.oci.image.manifest.v1+json"),
                "platform": {"os": "linux", "architecture": "amd64"},
            },
            {
                **_descriptor(b"arm64", "application/vnd.oci.image.manifest.v1+json"),
                "platform": {"os": "linux", "architecture": "arm64"},
            },
            {
                **_descriptor(b"other", "application/vnd.oci.image.manifest.v1+json"),
                "platform": {"os": "linux", "architecture": "386"},
            },
        ],
    }

    with pytest.raises(RegistryReportError, match="unsupported platform linux/386"):
        _image_descriptors(index, "ghcr.io/example/converter:1.7.0-full")


def test_image_index_skips_only_recognized_attestations():
    index = {
        "mediaType": "application/vnd.oci.image.index.v1+json",
        "manifests": [
            {
                **_descriptor(b"attestation", "application/vnd.oci.image.manifest.v1+json"),
                "platform": {"os": "unknown", "architecture": "unknown"},
                "annotations": {"vnd.docker.reference.type": "attestation-manifest"},
            },
            {
                **_descriptor(b"amd64", "application/vnd.oci.image.manifest.v1+json"),
                "platform": {"os": "linux", "architecture": "amd64"},
            },
            {
                **_descriptor(b"arm64", "application/vnd.oci.image.manifest.v1+json"),
                "platform": {"os": "linux", "architecture": "arm64"},
            },
        ],
    }

    descriptors = _image_descriptors(index, "ghcr.io/example/converter:1.7.0-full")

    assert set(descriptors) == {"amd64", "arm64"}


@pytest.mark.parametrize("version", ["v1.7.0", "1.7", "latest"])
def test_build_release_report_rejects_non_semver_version(version):
    with pytest.raises(RegistryReportError, match="semantic versioning"):
        build_release_report("ghcr.io/example/converter", version)


def test_build_release_report_rejects_image_digest_reference():
    with pytest.raises(RegistryReportError, match="without a digest"):
        build_release_report("ghcr.io/example/converter@sha256:deadbeef", "1.7.0")
