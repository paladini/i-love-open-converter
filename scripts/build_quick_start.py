"""Build or check an Essentials launcher ZIP using release-tagged Git blobs."""

import argparse
import hashlib
import re
import subprocess
import tomllib
from datetime import date
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
GUIDE_190_BLOB = "0b23e121f4982466df8852fe2f74771bb79a3542"
FILES = (
    "Start.cmd",
    "Stop.cmd",
    "converter.sh",
    "compose.yaml",
    ".env.essentials",
    ".env.example",
    "LICENSE",
    "SECURITY.md",
)
GATEWAY_FILES = (
    "compose.url-access.yaml",
    "compose.https-proxy.yaml",
    "docker/local-gateway.conf",
    "docker/local-gateway-https.conf",
)
GATEWAY_IMAGE = (
    "image: nginx:1.29-alpine@sha256:"
    "5616878291a2eed594aee8db4dade5878cf7edcb475e59193904b198d9b830de"
)


def blob(ref: str, name: str) -> bytes:
    return subprocess.check_output(["git", "cat-file", "blob", f"{ref}:{name}"], cwd=ROOT)


def release_files(version: str) -> tuple[date, dict[str, bytes]]:
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
        raise ValueError("Expected a release version such as 1.9.0")
    ref = f"refs/tags/v{version}"
    project = tomllib.loads(blob(ref, "pyproject.toml").decode())
    if project["project"]["version"] != version:
        raise ValueError("Version differs from pyproject.toml")
    heading = re.search(
        rf"^## \[{re.escape(version)}\] - (\d{{4}}-\d{{2}}-\d{{2}})$",
        blob(ref, "CHANGELOG.md").decode(),
        re.MULTILINE,
    )
    if not heading:
        raise ValueError("Missing dated changelog entry")
    names = FILES + (
        ("Update.cmd", "Update.ps1") if tuple(map(int, version.split("."))) >= (1, 9, 2) else ()
    )
    files = {name: blob(ref, name) for name in names}
    for name in ("Start.cmd", "Stop.cmd", *(["Update.cmd"] if "Update.cmd" in files else [])):
        files[name] = files[name].replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    for name, suffix in ((".env.essentials", "-essentials"), (".env.example", "")):
        lines = files[name].decode().splitlines()
        for key, value in {
            "IMAGE_TAG": version + suffix,
            "APP_BIND_ADDRESS": "127.0.0.1",
            "APP_PORT": "8080",
            "JOB_RETENTION_HOURS": "24",
        }.items():
            matches = [line for line in lines if re.match(rf"^\s*(?:export\s+)?{key}\s*=", line)]
            if matches != [f"{key}={value}"]:
                raise ValueError(f"Unexpected {key} in {name}")
    images = [
        line.strip()
        for line in files["compose.yaml"].decode().splitlines()
        if line.strip().startswith("image:")
    ]
    application_image = f"image: ghcr.io/paladini/i-love-open-converter:${{IMAGE_TAG:-{version}}}"
    if images == [application_image, GATEWAY_IMAGE, application_image]:
        files.update({name: blob(ref, name) for name in GATEWAY_FILES})
    elif images != [application_image, application_image]:
        raise ValueError("Unexpected Compose image defaults")
    # The 1.9.0 ZIP predates this generator. Its guide is pinned by Git blob ID.
    if version == "1.9.0":
        guide = subprocess.check_output(
            ["git", "cat-file", "blob", GUIDE_190_BLOB], cwd=ROOT
        ).decode()
    else:
        guide = blob(ref, "scripts/quick-start-guide.txt").decode()
    files["START-HERE.txt"] = guide.format(version=version).encode()
    return date.fromisoformat(heading[1]), files


def verify_checksum(path: Path, checksums: Path) -> None:
    matches = []
    for line in checksums.read_text(encoding="ascii").splitlines():
        match = re.fullmatch(r"([0-9a-fA-F]{64})  (.+)", line)
        if match and match[2] == path.name:
            matches.append(match[1].lower())
    if len(matches) != 1:
        raise ValueError("Expected exactly one checksum for the package")
    if hashlib.sha256(path.read_bytes()).hexdigest() != matches[0]:
        raise ValueError("Package checksum mismatch")


def build(version: str, destination: Path, *, verify: bool = False) -> Path:
    day, files = release_files(version)
    folder = f"i-love-open-converter-{version}"
    path = destination / f"{folder}-quick-start.zip"
    timestamp = (day.year, day.month, day.day, 0, 0, 0)

    def mode(name: str) -> int:
        return (0o100755 if name == "converter.sh" else 0o100644) << 16

    if not verify:
        destination.mkdir(parents=True, exist_ok=True)
        with ZipFile(path, "x", compression=ZIP_DEFLATED, compresslevel=6) as archive:
            for name, data in files.items():
                info = ZipInfo(f"{folder}/{name}", timestamp)
                info.create_system = 0
                info.external_attr = mode(name)
                archive.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=6)
    # zlib and zlib-ng produce different deflate streams. Compare uncompressed Git bytes.
    with ZipFile(path) as archive:
        if archive.namelist() != [f"{folder}/{name}" for name in files]:
            raise ValueError("Unexpected, missing, duplicate or out-of-order ZIP entries")
        for info, (name, data) in zip(archive.infolist(), files.items(), strict=True):
            if (
                info.file_size != len(data)
                or info.date_time != timestamp
                or info.external_attr != mode(name)
                or info.compress_type != ZIP_DEFLATED
                or archive.read(info) != data
            ):
                raise ValueError(f"Release content mismatch in {info.filename}")
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("directory", type=Path)
    parser.add_argument(
        "--verify", action="store_true", help="Check an existing ZIP without writing"
    )
    args = parser.parse_args()
    package = build(args.version, args.directory, verify=args.verify)
    print(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}")
