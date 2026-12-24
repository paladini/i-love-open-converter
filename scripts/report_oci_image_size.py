"""Report reproducible per-platform sizes from a Buildx OCI image export."""

from __future__ import annotations

import argparse
import gzip
import json
import sys
import tarfile
from pathlib import Path
from typing import Any

PLATFORMS = {
    "linux/amd64": "amd64",
    "linux/arm64": "arm64",
}
PROFILES = ("full", "images", "pdf", "essentials")
BASELINE_VERSION = "1.6.2"
# Published full-image compressed OCI payload from v1.6.2. The baseline is
# architecture-specific and intentionally does not imply a profile baseline.
FULL_BASELINE_BYTES = {
    "linux/amd64": 973_634_978,
    "linux/arm64": 908_273_414,
}
GZIP_MEDIA_TYPES = {
    "application/vnd.docker.image.rootfs.diff.tar.gzip",
    "application/vnd.oci.image.layer.v1.tar+gzip",
}
PLAIN_TAR_MEDIA_TYPES = {
    "application/vnd.docker.image.rootfs.diff.tar",
    "application/vnd.oci.image.layer.v1.tar",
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


class OCIReportError(ValueError):
    """The OCI export is invalid or cannot support the requested measurement."""


def _archive_member(archive: tarfile.TarFile, name: str, label: str) -> tarfile.TarInfo:
    try:
        member = archive.getmember(name)
    except KeyError as exc:
        raise OCIReportError(f"OCI export is missing the {label} blob") from exc
    if not member.isfile():
        raise OCIReportError(f"OCI {label} is not a regular file")
    return member


def _json_member(archive: tarfile.TarFile, name: str) -> dict[str, Any]:
    info = _archive_member(archive, name, name)
    member = archive.extractfile(info)
    if member is None:
        raise OCIReportError(f"OCI export is missing {name}")
    try:
        value = json.load(member)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise OCIReportError(f"OCI export contains invalid JSON in {name}") from exc
    if not isinstance(value, dict):
        raise OCIReportError(f"OCI export contains a non-object {name}")
    return value


def _descriptor_size(descriptor: dict[str, Any], label: str) -> int:
    size = descriptor.get("size")
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        raise OCIReportError(f"OCI {label} has an invalid size")
    return size


def _blob_member_name(descriptor: dict[str, Any], label: str) -> str:
    digest = descriptor.get("digest")
    if not isinstance(digest, str) or not digest.startswith("sha256:"):
        raise OCIReportError(f"OCI {label} has an unsupported digest")
    value = digest.removeprefix("sha256:")
    if len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise OCIReportError(f"OCI {label} has an invalid sha256 digest")
    return f"blobs/sha256/{value}"


def _descriptor_blob(
    archive: tarfile.TarFile, descriptor: dict[str, Any], label: str
) -> tuple[str, bytes]:
    name = _blob_member_name(descriptor, label)
    expected_size = _descriptor_size(descriptor, label)
    info = _archive_member(archive, name, label)
    member = archive.extractfile(info)
    if member is None:
        raise OCIReportError(f"OCI export is missing the {label} blob")
    content = member.read()
    if len(content) != expected_size:
        raise OCIReportError(f"OCI {label} blob size does not match its descriptor")
    return name, content


def _unpacked_layer_size(
    archive: tarfile.TarFile, descriptor: dict[str, Any], label: str
) -> tuple[int | None, str | None]:
    name = _blob_member_name(descriptor, label)
    expected_size = _descriptor_size(descriptor, label)
    info = _archive_member(archive, name, label)
    member = archive.extractfile(info)
    if member is None:
        raise OCIReportError(f"OCI export is missing the {label} blob")
    if info.size != expected_size:
        raise OCIReportError(f"OCI {label} blob size does not match its descriptor")

    media_type = descriptor.get("mediaType")
    if media_type in PLAIN_TAR_MEDIA_TYPES:
        return expected_size, None
    if media_type not in GZIP_MEDIA_TYPES:
        return None, f"unsupported layer media type: {media_type or 'missing'}"

    total = 0
    try:
        with gzip.GzipFile(fileobj=member) as decompressed:
            while chunk := decompressed.read(1024 * 1024):
                total += len(chunk)
    except (EOFError, OSError) as exc:
        raise OCIReportError(f"OCI {label} is not a valid gzip layer") from exc
    return total, None


def _find_image_manifest(
    archive: tarfile.TarFile, index: dict[str, Any], architecture: str
) -> dict[str, Any]:
    exact_matches: list[dict[str, Any]] = []
    platformless_matches: list[dict[str, Any]] = []
    visited_indexes: set[str] = set()

    def visit(descriptors: list[Any]) -> None:
        for descriptor in descriptors:
            if not isinstance(descriptor, dict):
                raise OCIReportError("OCI index contains a non-descriptor entry")
            annotations = descriptor.get("annotations")
            if (
                isinstance(annotations, dict)
                and annotations.get(ATTESTATION_REFERENCE_TYPE) == ATTESTATION_MANIFEST
            ):
                continue

            media_type = descriptor.get("mediaType")
            if media_type in IMAGE_INDEX_MEDIA_TYPES:
                name, index_bytes = _descriptor_blob(archive, descriptor, "nested index")
                if name in visited_indexes:
                    raise OCIReportError("OCI index contains a nested-index cycle")
                visited_indexes.add(name)
                try:
                    nested_index = json.loads(index_bytes)
                except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                    raise OCIReportError("OCI export contains invalid nested index JSON") from exc
                if not isinstance(nested_index, dict) or not isinstance(
                    nested_index.get("manifests"), list
                ):
                    raise OCIReportError("OCI nested index has no manifest list")
                visit(nested_index["manifests"])
                continue

            if media_type not in IMAGE_MANIFEST_MEDIA_TYPES:
                continue
            platform = descriptor.get("platform")
            if not isinstance(platform, dict):
                platformless_matches.append(descriptor)
            elif platform.get("os") == "linux" and platform.get("architecture") == architecture:
                exact_matches.append(descriptor)
            elif platform.get("os") in (None, "unknown") and platform.get("architecture") in (
                None,
                "unknown",
            ):
                platformless_matches.append(descriptor)

    manifests = index.get("manifests")
    if not isinstance(manifests, list):
        raise OCIReportError("OCI index has no manifest list")
    visit(manifests)

    if exact_matches:
        matches = exact_matches
    else:
        # OCI exporters may omit platform metadata from image descriptors inside
        # nested indexes. The selected image config is checked immediately after
        # this function to confirm its OS and architecture.
        matches = platformless_matches
    if len(matches) != 1:
        raise OCIReportError(
            f"expected one linux/{architecture} image manifest, found {len(matches)}"
        )
    return matches[0]


def measure_oci_image(
    oci_tar: Path,
    platform: str,
    profile: str,
    build_export_seconds: int | None = None,
) -> dict[str, Any]:
    """Measure one canonical profile's OCI manifest and layer blobs."""
    if platform not in PLATFORMS:
        raise OCIReportError(f"unsupported platform: {platform}")
    if profile not in PROFILES:
        raise OCIReportError(f"unsupported canonical profile: {profile}")
    architecture = PLATFORMS[platform]

    try:
        archive = tarfile.open(oci_tar, mode="r:*")
    except (OSError, tarfile.TarError) as exc:
        raise OCIReportError(f"cannot open OCI export: {oci_tar}") from exc

    with archive:
        index = _json_member(archive, "index.json")
        manifest_descriptor = _find_image_manifest(archive, index, architecture)
        _, manifest_bytes = _descriptor_blob(archive, manifest_descriptor, "manifest")
        try:
            manifest = json.loads(manifest_bytes)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise OCIReportError("OCI export contains invalid image manifest JSON") from exc
        if not isinstance(manifest, dict):
            raise OCIReportError("OCI export contains a non-object image manifest")

        config_descriptor = manifest.get("config")
        layers = manifest.get("layers")
        if not isinstance(config_descriptor, dict) or not isinstance(layers, list):
            raise OCIReportError("OCI image manifest is missing config or layers")
        _, config_bytes = _descriptor_blob(archive, config_descriptor, "config")
        try:
            config = json.loads(config_bytes)
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise OCIReportError("OCI export contains invalid image config JSON") from exc
        if (
            not isinstance(config, dict)
            or config.get("os") != "linux"
            or config.get("architecture") != architecture
        ):
            raise OCIReportError("OCI image config platform does not match the request")

        compressed_layer_bytes = 0
        unpacked_layer_bytes = 0
        unavailable_reasons: list[str] = []
        for index_number, layer in enumerate(layers):
            if not isinstance(layer, dict):
                raise OCIReportError(f"OCI layer {index_number} is not a descriptor")
            compressed_layer_bytes += _descriptor_size(layer, f"layer {index_number}")
            unpacked_size, unavailable_reason = _unpacked_layer_size(
                archive, layer, f"layer {index_number}"
            )
            if unpacked_size is None:
                if unavailable_reason and unavailable_reason not in unavailable_reasons:
                    unavailable_reasons.append(unavailable_reason)
            else:
                unpacked_layer_bytes += unpacked_size

        config_bytes_count = _descriptor_size(config_descriptor, "config")
        manifest_bytes_count = _descriptor_size(manifest_descriptor, "manifest")

    compressed_oci_payload_bytes = (
        compressed_layer_bytes + config_bytes_count + manifest_bytes_count
    )
    baseline_bytes = FULL_BASELINE_BYTES.get(platform) if profile == "full" else None
    baseline = (
        {
            "version": BASELINE_VERSION,
            "compressed_oci_payload_bytes": baseline_bytes,
        }
        if baseline_bytes is not None
        else None
    )
    delta_bytes = (
        compressed_oci_payload_bytes - baseline_bytes if baseline_bytes is not None else None
    )
    delta_percent = (
        (delta_bytes / baseline_bytes) * 100 if delta_bytes is not None and baseline_bytes else None
    )

    return {
        "schema_version": 2,
        "profile": profile,
        "platform": platform,
        "architecture": architecture,
        "compressed_layer_bytes": compressed_layer_bytes,
        "config_bytes": config_bytes_count,
        "manifest_bytes": manifest_bytes_count,
        "compressed_oci_payload_bytes": compressed_oci_payload_bytes,
        "baseline": baseline,
        "compressed_oci_payload_delta_bytes": delta_bytes,
        "compressed_oci_payload_delta_percent": delta_percent,
        "unpacked_layer_bytes": None if unavailable_reasons else unpacked_layer_bytes,
        "unpacked_unavailable_reasons": unavailable_reasons,
        "build_and_export_seconds": build_export_seconds,
        "method": (
            "sum the selected OCI manifest, config, and compressed layer descriptor sizes; "
            "exclude index.json and outer tar framing; decode gzip layers in a stream "
            "to measure uncompressed layer tar bytes. This is not an extracted rootfs "
            "size and does not deduplicate files or apply whiteouts"
        ),
    }


def _format_decimal_gb(byte_count: int) -> str:
    return f"{byte_count / 1_000_000_000:.3f} GB"


def render_markdown(report: dict[str, Any]) -> str:
    unpacked = report["unpacked_layer_bytes"]
    if unpacked is None:
        unavailable = "; ".join(report["unpacked_unavailable_reasons"])
        unpacked_text = f"Unavailable ({unavailable})"
    else:
        unpacked_text = f"{_format_decimal_gb(unpacked)} ({unpacked:,} bytes)"

    duration = report["build_and_export_seconds"]
    duration_text = "Unavailable" if duration is None else f"{duration} seconds"
    profile = report["profile"]
    baseline = report["baseline"]
    if baseline is None:
        baseline_text = f"No versioned baseline for the `{profile}` profile"
    else:
        baseline_value = baseline["compressed_oci_payload_bytes"]
        delta = report["compressed_oci_payload_delta_bytes"]
        delta_percent = report["compressed_oci_payload_delta_percent"]
        direction = "increase" if delta > 0 else "decrease" if delta < 0 else "no change"
        baseline_text = (
            f"v{baseline['version']} full image: {_format_decimal_gb(baseline_value)} "
            f"({baseline_value:,} bytes); {direction} of {abs(delta):,} bytes "
            f"({abs(delta_percent):.2f}%)"
        )
    return "\n".join(
        [
            f"## `{profile}` profile OCI image — `{report['platform']}`",
            "",
            "| Measurement | Result |",
            "| --- | --- |",
            (
                "| Compressed OCI payload | "
                f"{_format_decimal_gb(report['compressed_oci_payload_bytes'])} "
                f"({report['compressed_oci_payload_bytes']:,} bytes) |"
            ),
            (
                "| Compressed layer blobs | "
                f"{_format_decimal_gb(report['compressed_layer_bytes'])} "
                f"({report['compressed_layer_bytes']:,} bytes) |"
            ),
            f"| Unpacked layer bytes | {unpacked_text} |",
            f"| Build and OCI export duration | {duration_text} |",
            f"| Compressed payload baseline | {baseline_text} |",
            "",
            f"Method: {report['method']}.",
            "",
        ]
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("oci_tar", type=Path)
    parser.add_argument("--platform", required=True, choices=sorted(PLATFORMS))
    parser.add_argument("--profile", required=True, choices=PROFILES)
    parser.add_argument("--build-export-seconds", type=int)
    parser.add_argument("--json-output", type=Path, required=True)
    parser.add_argument("--summary-file", type=Path)
    args = parser.parse_args()

    if args.build_export_seconds is not None and args.build_export_seconds < 0:
        parser.error("--build-export-seconds must be non-negative")
    try:
        report = measure_oci_image(
            args.oci_tar,
            args.platform,
            args.profile,
            build_export_seconds=args.build_export_seconds,
        )
        args.json_output.write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        markdown = render_markdown(report)
        if args.summary_file:
            with args.summary_file.open("a", encoding="utf-8") as summary:
                summary.write(markdown)
        print(markdown, end="")
    except (OSError, OCIReportError) as exc:
        print(f"OCI image-size report failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
