import sys
from pathlib import Path
from zipfile import ZipFile

import pytest

ROOT = Path(__file__).parents[1]
sys.path.insert(0, str(ROOT))

from scripts import build_quick_start as bundle  # noqa: E402

VERSION = "2.10.3"
FOLDER = f"i-love-open-converter-{VERSION}"


@pytest.fixture
def blobs(monkeypatch):
    data = {name: b"tracked\n" for name in (*bundle.FILES, "Update.cmd", "Update.ps1")}
    data["pyproject.toml"] = f'[project]\nversion = "{VERSION}"'.encode()
    data["CHANGELOG.md"] = f"## [{VERSION}] - 2027-01-02\n".encode()
    data["scripts/quick-start-guide.txt"] = b"Version {version}\n"
    data["compose.yaml"] = (
        f"    image: ghcr.io/paladini/i-love-open-converter:${{IMAGE_TAG:-{VERSION}}}\n" * 2
    ).encode()
    for name, suffix in ((".env.essentials", "-essentials"), (".env.example", "")):
        data[name] = (
            f"IMAGE_TAG={VERSION}{suffix}\nAPP_BIND_ADDRESS=127.0.0.1\n"
            "APP_PORT=8080\nJOB_RETENTION_HOURS=24\n"
        ).encode()
    data[".env"] = b"private"
    data["data/input.png"] = b"private"

    def read(ref, name):
        assert ref == f"refs/tags/v{VERSION}"
        return data[name]

    monkeypatch.setattr(bundle, "blob", read)
    return data


def test_rebuild_and_verify_allowlisted_blobs(blobs, tmp_path):
    first = bundle.build(VERSION, tmp_path)
    assert first.read_bytes() == bundle.build(VERSION, tmp_path / "second").read_bytes()
    assert bundle.build(VERSION, tmp_path, verify=True) == first
    with pytest.raises(FileExistsError):
        bundle.build(VERSION, tmp_path)
    with ZipFile(first) as archive:
        assert archive.namelist() == [
            f"{FOLDER}/{name}"
            for name in (*bundle.FILES, "Update.cmd", "Update.ps1", "START-HERE.txt")
        ]
        assert archive.read(f"{FOLDER}/Start.cmd") == b"tracked\r\n"
        assert archive.read(f"{FOLDER}/converter.sh") == b"tracked\n"
        assert archive.read(f"{FOLDER}/START-HERE.txt") == b"Version 2.10.3\n"
        assert archive.infolist()[0].date_time == (2027, 1, 2, 0, 0, 0)
    blobs["Stop.cmd"] = b"changed\n"
    with pytest.raises(ValueError, match="content mismatch"):
        bundle.build(VERSION, tmp_path, verify=True)
    with ZipFile(first, "a") as archive:
        archive.writestr(f"{FOLDER}/.env", b"forbidden")
    with pytest.raises(ValueError, match="ZIP entries"):
        bundle.build(VERSION, tmp_path, verify=True)


def test_quick_start_includes_gateway_configuration_only_when_compose_needs_it(blobs, tmp_path):
    application_image = f"image: ghcr.io/paladini/i-love-open-converter:${{IMAGE_TAG:-{VERSION}}}"
    blobs["compose.yaml"] = (
        f"{application_image}\n{bundle.GATEWAY_IMAGE}\n{application_image}\n"
    ).encode()
    for name in bundle.GATEWAY_FILES:
        blobs[name] = b"gateway config\n"
    package = bundle.build(VERSION, tmp_path)
    with ZipFile(package) as archive:
        for name in bundle.GATEWAY_FILES:
            assert archive.read(f"{FOLDER}/{name}") == b"gateway config\n"
    assert bundle.build(VERSION, tmp_path, verify=True) == package
    blobs[bundle.GATEWAY_FILES[0]] = b"changed\n"
    with pytest.raises(ValueError, match="content mismatch"):
        bundle.build(VERSION, tmp_path, verify=True)


@pytest.mark.parametrize(
    ("file", "bad_value"),
    [
        ("pyproject.toml", b'[project]\nversion="0.0.1"'),
        ("CHANGELOG.md", b"## [Unreleased]"),
        (".env.essentials", b"IMAGE_TAG=latest\n"),
        (".env.example", b"APP_BIND_ADDRESS=0.0.0.0\n"),
        ("compose.yaml", b"image: wrong"),
    ],
)
def test_invalid_tagged_configuration_fails_before_writing(blobs, tmp_path, file, bad_value):
    if file.startswith(".env"):
        blobs[file] += b" export " + bad_value
    else:
        blobs[file] = bad_value
    with pytest.raises(ValueError):
        bundle.build(VERSION, tmp_path)
    assert not list(tmp_path.iterdir())


def test_version_must_be_numeric_before_any_git_lookup(blobs, tmp_path):
    with pytest.raises(ValueError, match="release version"):
        bundle.build("../main", tmp_path)


def test_190_guide_is_independent_of_head(blobs, monkeypatch, tmp_path):
    version = "1.9.0"
    blobs["pyproject.toml"] = b'[project]\nversion = "1.9.0"'
    blobs["CHANGELOG.md"] = b"## [1.9.0] - 2026-12-25\n"
    for name in ("compose.yaml", ".env.essentials", ".env.example"):
        blobs[name] = blobs[name].replace(VERSION.encode(), version.encode())

    def tagged_blob(ref, name):
        assert ref == "refs/tags/v1.9.0"
        assert name != "scripts/quick-start-guide.txt"
        return blobs[name]

    def pinned_guide(command, *, cwd):
        assert command == ["git", "cat-file", "blob", bundle.GUIDE_190_BLOB]
        return b"Original {version} guide\n"

    monkeypatch.setattr(bundle, "blob", tagged_blob)
    monkeypatch.setattr(bundle.subprocess, "check_output", pinned_guide)
    package = bundle.build(version, tmp_path)
    blobs["scripts/quick-start-guide.txt"] = b"Changed HEAD {version} guide\n"
    assert bundle.build(version, tmp_path, verify=True) == package
    with ZipFile(package) as archive:
        assert (
            archive.read("i-love-open-converter-1.9.0/START-HERE.txt") == b"Original 1.9.0 guide\n"
        )


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_published_checksum_accepts_common_line_endings(tmp_path, newline):
    import hashlib

    package = tmp_path / "package.zip"
    package.write_bytes(b"release contents")
    checksum = hashlib.sha256(package.read_bytes()).hexdigest()
    manifest = tmp_path / "SHA256SUMS"
    manifest.write_bytes(f"{checksum}  {package.name}{newline}".encode())
    bundle.verify_checksum(package, manifest)
    package.write_bytes(b"modified")
    with pytest.raises(ValueError, match="mismatch"):
        bundle.verify_checksum(package, manifest)
    manifest.write_bytes(f"{checksum}  {package.name}{newline}".encode() * 2)
    with pytest.raises(ValueError, match="exactly one"):
        bundle.verify_checksum(package, manifest)
