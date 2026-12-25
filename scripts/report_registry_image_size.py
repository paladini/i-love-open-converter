"""Report profile image tags and compressed OCI payload sizes from a registry."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

PROFILES = ("full", "images", "pdf")
PLATFORMS = {"amd64": "linux/amd64", "arm64": "linux/arm64"}
BASELINE_VERSION = "1.6.2"
FULL_BASELINE_BYTES = {
    "linux/amd64": 973_634_978,
    "linux/arm64": 908_273_414,
}
IMAGE_MANIFEST_MEDIA_TYPES = {
    "application/vnd.docker.distribution.manifest.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
}
IMAGE_INDEX_MEDIA_TYPES = {
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.index.v1+json",
}
ATTESTATION_REFERENCE_TYPE = "vnd.docker.reference.type"
ATTESTATION_MANIFEST = "attestation-manifest"
SEMVER_PATTERN = re.compile(r"^\d+\.\d+\.\d+$")


class RegistryReportError(ValueError):
    """The registry manifests cannot support a trustworthy image-size report."""


def _descriptor_size(descriptor: dict[str, Any], label: str) -> int:
    size = descriptor.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise RegistryReportError(f"{label} has an invalid size")
    return size


def _descriptor_digest(descriptor: dict[str, Any], label: str) -> str:
    digest = descriptor.get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise RegistryReportError(f"{label} has an invalid sha256 digest")
    return digest


def _inspect_raw(reference: str) -> str:
    try:
        completed = subprocess.run(
            ["docker", "buildx", "imagetools", "inspect", reference, "--raw"],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
        )
    except OSError as exc:
        raise RegistryReportError(
            f"could not run Docker Buildx to inspect {reference}: {exc}"
        ) from exc
    if completed.returncode != 0:
        detail = completed.stderr.strip() or f"exit code {completed.returncode}"
        raise RegistryReportError(f"could not inspect {reference}: {detail}")
    return completed.stdout


def _read_json(raw: str, label: str) -> dict[str, Any]:
    try:
        value = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise RegistryReportError(f"{label} contains invalid JSON") from exc
    if not isinstance(value, dict):
        raise RegistryReportError(f"{label} is not a JSON object")
    return value


def _is_attestation(descriptor: dict[str, Any]) -> bool:
    annotations = descriptor.get("annotations")
    return (
        isinstance(annotations, dict)
        and annotations.get(ATTESTATION_REFERENCE_TYPE) == ATTESTATION_MANIFEST
    )


def _image_descriptors(index: dict[str, Any], reference: str) -> dict[str, dict[str, Any]]:
    if index.get("mediaType") not in IMAGE_INDEX_MEDIA_TYPES:
        raise RegistryReportError(f"{reference} is not a multi-platform image index")
    manifests = index.get("manifests")
    if not isinstance(manifests, list):
        raise RegistryReportError(f"{reference} has no manifest list")

    found: dict[str, dict[str, Any]] = {}
    for descriptor in manifests:
        if not isinstance(descriptor, dict):
            raise RegistryReportError(f"{reference} contains a non-descriptor entry")
        if _is_attestation(descriptor):
            continue
        media_type = descriptor.get("mediaType")
        platform = descriptor.get("platform")
        if media_type not in IMAGE_MANIFEST_MEDIA_TYPES or not isinstance(platform, dict):
            raise RegistryReportError(f"{reference} contains an unsupported non-attestation entry")
        os_name = platform.get("os")
        architecture = platform.get("architecture")
        if os_name != "linux" or architecture not in PLATFORMS:
            raise RegistryReportError(
                f"{reference} contains unsupported platform {os_name}/{architecture}"
            )
        if architecture in found:
            raise RegistryReportError(
                f"{reference} contains duplicate linux/{architecture} entries"
            )
        _descriptor_digest(descriptor, f"linux/{architecture} manifest")
        _descriptor_size(descriptor, f"linux/{architecture} manifest")
        found[architecture] = descriptor

    if set(found) != set(PLATFORMS):
        missing = ", ".join(
            PLATFORMS[architecture] for architecture in PLATFORMS if architecture not in found
        )
        raise RegistryReportError(
            f"{reference} must contain exactly linux/amd64 and linux/arm64; missing {missing}"
        )
    return found


def _measure_manifest(
    image: str,
    tag: str,
    architecture: str,
    descriptor: dict[str, Any],
    inspect_raw: Callable[[str], str],
) -> dict[str, Any]:
    platform = PLATFORMS[architecture]
    digest = _descriptor_digest(descriptor, f"{platform} manifest")
    manifest_reference = f"{image}@{digest}"
    manifest = _read_json(inspect_raw(manifest_reference), manifest_reference)
    if manifest.get("mediaType") not in IMAGE_MANIFEST_MEDIA_TYPES:
        raise RegistryReportError(f"{manifest_reference} is not an image manifest")

    config = manifest.get("config")
    layers = manifest.get("layers")
    if not isinstance(config, dict) or not isinstance(layers, list):
        raise RegistryReportError(f"{manifest_reference} is missing config or layers")
    config_bytes = _descriptor_size(config, f"{platform} config")
    _descriptor_digest(config, f"{platform} config")
    compressed_layer_bytes = 0
    for layer_number, layer in enumerate(layers):
        if not isinstance(layer, dict):
            raise RegistryReportError(
                f"{manifest_reference} layer {layer_number} is not a descriptor"
            )
        compressed_layer_bytes += _descriptor_size(layer, f"{platform} layer {layer_number}")
        _descriptor_digest(layer, f"{platform} layer {layer_number}")

    manifest_bytes = _descriptor_size(descriptor, f"{platform} manifest")
    compressed_payload_bytes = compressed_layer_bytes + config_bytes + manifest_bytes
    return {
        "platform": platform,
        "architecture": architecture,
        "image_tag": tag,
        "manifest_digest": digest,
        "compressed_layer_bytes": compressed_layer_bytes,
        "config_bytes": config_bytes,
        "manifest_bytes": manifest_bytes,
        "compressed_oci_payload_bytes": compressed_payload_bytes,
    }


def build_release_report(
    image: str,
    version: str,
    dockerhub_image: str | None = None,
    *,
    inspect_raw: Callable[[str], str] = _inspect_raw,
) -> dict[str, Any]:
    """Inspect every canonical version tag and measure its platform payloads."""
    if not image or "@" in image:
        raise RegistryReportError("image must be a registry repository name without a digest")
    if dockerhub_image is not None and (not dockerhub_image or "@" in dockerhub_image):
        raise RegistryReportError("Docker Hub image must be a repository name without a digest")
    if not SEMVER_PATTERN.fullmatch(version):
        raise RegistryReportError("version must use semantic versioning without a leading v")

    registries: list[tuple[str, str]] = [("ghcr", image)]
    if dockerhub_image:
        registries.append(("dockerhub", dockerhub_image))

    profiles = PROFILES
    if tuple(map(int, version.split("."))) >= (1, 9, 0):
        profiles += ("essentials",)
    measurements: list[dict[str, Any]] = []
    for registry, registry_image in registries:
        for profile in profiles:
            tag = f"{version}-{profile}"
            reference = f"{registry_image}:{tag}"
            index = _read_json(inspect_raw(reference), reference)
            descriptors = _image_descriptors(index, reference)
            for architecture in PLATFORMS:
                measurement = _measure_manifest(
                    registry_image,
                    tag,
                    architecture,
                    descriptors[architecture],
                    inspect_raw,
                )
                measurement["registry"] = registry
                measurement["profile"] = profile
                measurement["unpacked_layer_bytes"] = None
                measurement["unpacked_unavailable_reason"] = (
                    "Registry manifest inspection does not download or decompress layer blobs."
                )
                baseline_bytes = (
                    FULL_BASELINE_BYTES[measurement["platform"]] if profile == "full" else None
                )
                measurement["baseline"] = (
                    {
                        "version": BASELINE_VERSION,
                        "compressed_oci_payload_bytes": baseline_bytes,
                    }
                    if baseline_bytes is not None
                    else None
                )
                measurement["compressed_oci_payload_delta_bytes"] = (
                    measurement["compressed_oci_payload_bytes"] - baseline_bytes
                    if baseline_bytes is not None
                    else None
                )
                measurements.append(measurement)

    return {
        "schema_version": 1,
        "version": version,
        "profiles": list(profiles),
        "registries": {registry: registry_image for registry, registry_image in registries},
        "measurements": measurements,
        "unpacked_layer_bytes": None,
        "unpacked_unavailable_reason": (
            "Registry manifest inspection does not download or decompress layer blobs."
        ),
        "method": (
            "For each platform, sum the child image manifest descriptor size, config size, "
            "and layer descriptor sizes. This matches compressed OCI payload bytes and "
            "excludes the multi-platform index and transport framing."
        ),
    }


def _format_decimal_gb(byte_count: int) -> str:
    return f"{byte_count / 1_000_000_000:.3f} GB"


def render_markdown(report: dict[str, Any]) -> str:
    rows = [
        "# Release profile image manifest and size summary",
        "",
        f"Version: `{report['version']}`",
        "",
        (
            "| Registry | Profile | Platform | Image tag | Compressed OCI payload | "
            "v1.6.2 full baseline | Delta | Manifest digest |"
        ),
        "| --- | --- | --- | --- | ---: | ---: | ---: | --- |",
    ]
    for item in report["measurements"]:
        baseline = item["baseline"]
        baseline_text = (
            f"{baseline['compressed_oci_payload_bytes']:,} bytes"
            if baseline is not None
            else "No profile baseline"
        )
        delta = item["compressed_oci_payload_delta_bytes"]
        delta_text = f"{delta:+,} bytes" if delta is not None else "—"
        rows.append(
            "| {registry} | `{profile}` | `{platform}` | `{tag}` | {size} ({bytes:,} bytes) | "
            "{baseline} | {delta} | `{digest}` |".format(
                registry=item["registry"],
                profile=item["profile"],
                platform=item["platform"],
                tag=item["image_tag"],
                size=_format_decimal_gb(item["compressed_oci_payload_bytes"]),
                bytes=item["compressed_oci_payload_bytes"],
                baseline=baseline_text,
                delta=delta_text,
                digest=item["manifest_digest"],
            )
        )
    rows.extend(
        [
            "",
            (
                "Unpacked layer bytes: **Unavailable**. This report reads registry manifest "
                "metadata and does not download or decompress layers."
            ),
            "",
            f"Method: {report['method']}",
            "",
        ]
    )
    return "\n".join(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="GHCR repository, without a tag")
    parser.add_argument("--dockerhub-image", help="Optional Docker Hub repository, without a tag")
    parser.add_argument("--version", required=True, help="Semantic version without a leading v")
    parser.add_argument("--json-output", type=Path, required=True)
    parser.add_argument("--markdown-output", type=Path, required=True)
    args = parser.parse_args()

    try:
        report = build_release_report(args.image, args.version, args.dockerhub_image)
        args.json_output.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        markdown = render_markdown(report)
        args.markdown_output.write_text(markdown, encoding="utf-8")
        print(markdown, end="")
    except (OSError, RegistryReportError) as exc:
        print(f"Registry image-size report failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
