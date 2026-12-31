from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile, ZipInfo

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "Update.ps1"
SHELL = shutil.which("pwsh") or shutil.which("powershell")
pytestmark = pytest.mark.skipif(os.name != "nt" or not SHELL, reason="Windows PowerShell required")
FILES = (
    "Start.cmd",
    "Stop.cmd",
    "converter.sh",
    "compose.yaml",
    ".env.essentials",
    ".env.example",
    "LICENSE",
    "SECURITY.md",
    "START-HERE.txt",
)


def invoke(
    source: Path, destination: Path, package: Path, checksum: Path
) -> subprocess.CompletedProcess:
    env = os.environ | {
        "TEST_SCRIPT": str(SCRIPT),
        "TEST_SOURCE": str(source),
        "TEST_DEST": str(destination),
        "TEST_ZIP": str(package),
        "TEST_SUM": str(checksum),
    }
    command = (
        "$ErrorActionPreference='Stop'; . $env:TEST_SCRIPT -LibraryOnly; "
        "New-UpdatedInstallation -Source $env:TEST_SOURCE -Destination $env:TEST_DEST "
        "-Version 1.9.2 -Package $env:TEST_ZIP -Checksums $env:TEST_SUM"
    )
    assert SHELL is not None
    return subprocess.run(
        [SHELL, "-NoProfile", "-Command", command],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )


@pytest.fixture
def setup(tmp_path: Path):
    source = tmp_path / "old folder"
    source.mkdir()
    (source / ".env").write_text(
        "IMAGE_TAG=1.9.1-essentials\nAPP_PORT=8123\nALLOWED_OPERATIONS=image.resize\n",
        encoding="utf-8",
    )
    (source / "data").mkdir()
    (source / "data" / "db.sqlite3").write_bytes(b"private synthetic data")
    package = tmp_path / "i-love-open-converter-1.9.2-quick-start.zip"
    with ZipFile(package, "w") as archive:
        for name in FILES:
            content = {
                ".env.essentials": "IMAGE_TAG=1.9.2-essentials\n",
                ".env.example": "IMAGE_TAG=1.9.2\n",
                "compose.yaml": "image: ${IMAGE_TAG:-1.9.2}\n",
            }.get(name, f"new {name}")
            archive.writestr(f"i-love-open-converter-1.9.2/{name}", content)
    checksum = tmp_path / "SHA256SUMS"
    checksum.write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    return source, tmp_path / "new folder", package, checksum


def test_copies_configuration_and_data_and_keeps_original(setup):
    source, destination, package, checksum = setup
    result = invoke(source, destination, package, checksum)
    assert result.returncode == 0, result.stderr
    assert (destination / "data/db.sqlite3").read_bytes() == b"private synthetic data"
    assert "IMAGE_TAG=1.9.2-essentials" in (destination / ".env").read_text()
    assert "ALLOWED_OPERATIONS=image.resize" in (destination / ".env").read_text()
    assert "IMAGE_TAG=1.9.1-essentials" in (source / ".env").read_text()
    assert (source / "data/db.sqlite3").read_bytes() == b"private synthetic data"
    assert invoke(source, destination, package, checksum).returncode != 0


def test_rejects_bad_checksum_before_creating_destination(setup):
    source, destination, package, checksum = setup
    checksum.write_text("0" * 64 + "  " + package.name + "\n")
    assert invoke(source, destination, package, checksum).returncode != 0
    assert not destination.exists()
    assert (source / "data/db.sqlite3").exists()


def test_rejects_unsafe_archive_before_creating_destination(setup):
    source, destination, package, checksum = setup
    with ZipFile(package, "a") as archive:
        archive.writestr("i-love-open-converter-1.9.2/../../escape", "bad")
    checksum.write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    assert invoke(source, destination, package, checksum).returncode != 0
    assert not destination.exists()
    assert not (source.parent / "escape").exists()


def test_rejects_package_with_wrong_embedded_version(setup):
    source, destination, package, checksum = setup
    with ZipFile(package, "w") as archive:
        for name in FILES:
            content = {
                ".env.essentials": "IMAGE_TAG=1.9.1-essentials\n",
                ".env.example": "IMAGE_TAG=1.9.2\n",
                "compose.yaml": "image: ${IMAGE_TAG:-1.9.2}\n",
            }.get(name, f"new {name}")
            archive.writestr(f"i-love-open-converter-1.9.2/{name}", content)
    checksum.write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    assert invoke(source, destination, package, checksum).returncode != 0
    assert not destination.exists()


def test_rejects_destination_inside_old_installation(setup):
    source, _, package, checksum = setup
    destination = source / "nested"
    assert invoke(source, destination, package, checksum).returncode != 0
    assert not destination.exists()
    assert (source / "data/db.sqlite3").exists()


@pytest.mark.skipif(not os.getenv("ILOC_UPDATE_TEST_IMAGE"), reason="Docker integration is opt-in")
def test_queue_guard_in_real_isolated_container(tmp_path: Path):
    data = tmp_path / "data with spaces"
    data.mkdir()
    db = data / "i-love-open-converter.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE conversion_jobs (state TEXT)")
        connection.execute("INSERT INTO conversion_jobs VALUES ('queued')")
    shell = SHELL
    assert shell is not None
    env = os.environ | {"TEST_SCRIPT": str(SCRIPT), "TEST_DATA": str(data)}
    command = (
        "$ErrorActionPreference='Stop'; . $env:TEST_SCRIPT -LibraryOnly; "
        "Assert-DrainedQueue -DataPath $env:TEST_DATA -Image $env:ILOC_UPDATE_TEST_IMAGE"
    )

    def check():
        return subprocess.run(
            [shell, "-NoProfile", "-Command", command],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    assert check().returncode != 0
    with sqlite3.connect(db) as connection:
        connection.execute("UPDATE conversion_jobs SET state='succeeded'")
    result = check()
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "mode", ["success", "cancel", "download_error", "queued", "docker_missing", "concurrent"]
)
def test_guided_flow_preserves_old_copy(setup, mode):
    source, destination, package, checksum = setup
    (source / "data/i-love-open-converter.sqlite3").write_bytes(b"synthetic database")
    (source / "data/artifact.bin").write_bytes(b"before")
    shell = SHELL
    assert shell is not None
    env = os.environ | {
        "TEST_SCRIPT": str(SCRIPT),
        "TEST_SOURCE": str(source),
        "TEST_DEST": str(destination),
        "TEST_ZIP": str(package),
        "TEST_SUM": str(checksum),
        "TEST_MODE": mode,
    }
    command = r"""
$script:prompt = 0
function Read-Host { param($Prompt)
    Write-Host $Prompt
    $script:prompt++
    switch ($script:prompt) {
      1 { return $env:TEST_SOURCE }
      2 { return '1.9.2' }
      3 { return $env:TEST_DEST }
      4 { if ($env:TEST_MODE -eq 'cancel') { return 'NO' }; return 'YES' }
    }
}
function Invoke-WebRequest { param([switch]$UseBasicParsing, $Uri, $OutFile)
    if ($env:TEST_MODE -eq 'download_error') { throw 'interrupted download' }
    if ($Uri -like '*SHA256SUMS') { Copy-Item -LiteralPath $env:TEST_SUM -Destination $OutFile }
    else { Copy-Item -LiteralPath $env:TEST_ZIP -Destination $OutFile }
}
function docker {
    $global:LASTEXITCODE = 0
    if (($args -contains 'info') -and $env:TEST_MODE -eq 'docker_missing') {
        $global:LASTEXITCODE = 1
    }
    if ($args -contains 'config') { return 'fake-local-image' }
    if (($args -contains 'run') -and $env:TEST_MODE -eq 'queued') { $global:LASTEXITCODE = 3 }
    if (($args -contains 'run') -and $env:TEST_MODE -eq 'concurrent') {
        [IO.File]::WriteAllText((Join-Path $env:TEST_SOURCE 'data/artifact.bin'), 'during')
    }
}
& $env:TEST_SCRIPT
"""
    result = subprocess.run(
        [shell, "-NoProfile", "-Command", command],
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert (source / "data/i-love-open-converter.sqlite3").read_bytes() == b"synthetic database"
    assert "IMAGE_TAG=1.9.1-essentials" in (source / ".env").read_text()
    assert "cannot prevent a new writer" in result.stdout
    assert "nao impede novas escritas" in result.stdout
    assert "Type YES / Digite YES para continuar" in result.stdout
    if mode in {"success", "concurrent"}:
        assert result.returncode == 0, result.stderr
        if mode == "concurrent":
            # A writer starting after inspection is outside the updater's exclusion.
            assert (source / "data/artifact.bin").read_bytes() == b"during"
            assert (destination / "data/artifact.bin").read_bytes() == b"during"
        assert (
            destination / "data/i-love-open-converter.sqlite3"
        ).read_bytes() == b"synthetic database"
        assert "IMAGE_TAG=1.9.2-essentials" in (destination / ".env").read_text()
    else:
        assert not destination.exists()
        assert result.returncode == (0 if mode == "cancel" else 1), result.stderr
        if mode != "cancel":
            assert "run Start.cmd in the old folder" in result.stderr
            assert "execute Start.cmd na pasta antiga" in result.stderr


@pytest.mark.skipif(not os.getenv("ILOC_UPDATE_TEST_IMAGE"), reason="Docker integration is opt-in")
def test_running_container_with_data_mount_is_rejected(tmp_path: Path):
    data = tmp_path / "data with spaces"
    data.mkdir()
    image = os.environ["ILOC_UPDATE_TEST_IMAGE"]
    container = subprocess.check_output(
        [
            "docker",
            "--context",
            "desktop-linux",
            "run",
            "-d",
            "--rm",
            "--network",
            "none",
            "--mount",
            f"type=bind,src={data},dst=/data,readonly",
            "--entrypoint",
            "sleep",
            image,
            "60",
        ],
        text=True,
        timeout=30,
    ).strip()
    shell = SHELL
    assert shell is not None
    env = os.environ | {"TEST_SCRIPT": str(SCRIPT), "TEST_DATA": str(data)}
    command = (
        "$ErrorActionPreference='Stop'; . $env:TEST_SCRIPT -LibraryOnly; "
        "Assert-NoRunningDataMounts -DataPath $env:TEST_DATA"
    )

    def check():
        return subprocess.run(
            [shell, "-NoProfile", "-Command", command],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )

    try:
        result = check()
        assert result.returncode != 0
        assert "Another running container" in result.stderr
    finally:
        subprocess.run(
            ["docker", "--context", "desktop-linux", "stop", container],
            capture_output=True,
            check=True,
            timeout=30,
        )
    result = check()
    assert result.returncode == 0, result.stderr


def test_rejects_archive_symlink_before_extracting(setup):
    source, destination, package, checksum = setup
    with ZipFile(package, "a") as archive:
        info = ZipInfo("i-love-open-converter-1.9.2/Update.ps1")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        archive.writestr(info, "target")
    checksum.write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    assert invoke(source, destination, package, checksum).returncode != 0
    assert not destination.exists()


def test_real_gateway_package_preserves_data_and_configuration(setup):
    source, destination, package, checksum = setup
    root = SCRIPT.parent
    names = (
        "Start.cmd",
        "Stop.cmd",
        "converter.sh",
        "compose.yaml",
        ".env.essentials",
        ".env.example",
        "LICENSE",
        "SECURITY.md",
        "Update.cmd",
        "Update.ps1",
        "compose.url-access.yaml",
        "compose.https-proxy.yaml",
        "docker/local-gateway.conf",
        "docker/local-gateway-https.conf",
    )
    with ZipFile(package, "w") as archive:
        for name in names:
            data = (root / name).read_bytes()
            if name in {"compose.yaml", ".env.essentials", ".env.example"}:
                data = data.replace(b"1.9.1", b"1.9.2")
            archive.writestr(f"i-love-open-converter-1.9.2/{name}", data)
        archive.writestr("i-love-open-converter-1.9.2/START-HERE.txt", "synthetic")
    checksum.write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    result = invoke(source, destination, package, checksum)
    assert result.returncode == 0, result.stderr
    assert (destination / "docker/local-gateway.conf").read_bytes() == (
        root / "docker/local-gateway.conf"
    ).read_bytes()
    assert (destination / "data/db.sqlite3").read_bytes() == b"private synthetic data"
    assert "ALLOWED_OPERATIONS=image.resize" in (destination / ".env").read_text()
    assert "IMAGE_TAG=1.9.1-essentials" in (source / ".env").read_text()


@pytest.mark.parametrize("complete", [True, False])
def test_gateway_package_requires_all_gateway_files(setup, complete):
    source, destination, package, checksum = setup
    gateway_files = (
        "compose.url-access.yaml",
        "compose.https-proxy.yaml",
        "docker/local-gateway.conf",
        "docker/local-gateway-https.conf",
    )
    with ZipFile(package, "a") as archive:
        for name in gateway_files if complete else gateway_files[:1]:
            archive.writestr(f"i-love-open-converter-1.9.2/{name}", "test gateway")
    checksum.write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    result = invoke(source, destination, package, checksum)
    if complete:
        assert result.returncode == 0, result.stderr
        assert (destination / "docker/local-gateway.conf").read_text() == "test gateway"
    else:
        assert result.returncode != 0
        assert not destination.exists()


@pytest.mark.skipif(not os.getenv("ILOC_UPDATE_TEST_IMAGE"), reason="Docker integration is opt-in")
def test_queue_guard_reads_uncheckpointed_wal(tmp_path: Path):
    data = tmp_path / "wal with spaces"
    data.mkdir()
    db = data / "i-love-open-converter.sqlite3"
    with sqlite3.connect(db) as connection:
        connection.execute("CREATE TABLE conversion_jobs (state TEXT)")
    # Simulate an interrupted process after its committed change reached the WAL.
    writer = (
        "import os,sqlite3,sys; c=sqlite3.connect(sys.argv[1]); "
        "c.execute('PRAGMA journal_mode=WAL'); c.execute('PRAGMA wal_autocheckpoint=0'); "
        "c.execute(\"INSERT INTO conversion_jobs VALUES ('queued')\"); c.commit(); os._exit(0)"
    )
    subprocess.run([sys.executable, "-c", writer, str(db)], check=True, timeout=20)
    assert Path(str(db) + "-wal").exists()
    assert SHELL is not None
    env = os.environ | {"TEST_SCRIPT": str(SCRIPT), "TEST_DATA": str(data)}
    command = (
        "$ErrorActionPreference='Stop'; . $env:TEST_SCRIPT -LibraryOnly; "
        "Assert-DrainedQueue -DataPath $env:TEST_DATA -Image $env:ILOC_UPDATE_TEST_IMAGE"
    )
    result = subprocess.run(
        [SHELL, "-NoProfile", "-Command", command],
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode != 0
    assert result.stdout.strip() == "1"
    assert Path(str(db) + "-wal").exists()


def test_rejects_destination_under_junction_into_source(setup):
    source, _, package, checksum = setup
    junction = source.parent / "shortcut"
    result = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(source)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert result.returncode == 0, result.stderr
    try:
        result = invoke(source, junction / "nested", package, checksum)
        assert result.returncode != 0
        assert not (source / "nested").exists()
        assert (source / "data/db.sqlite3").read_bytes() == b"private synthetic data"
    finally:
        junction.rmdir()


def test_linux_socket_is_verified_and_unknown_linux_bind_fails_closed(tmp_path: Path):
    data = tmp_path / "data"
    data.mkdir()
    assert SHELL is not None
    env = os.environ | {"TEST_SCRIPT": str(SCRIPT), "TEST_DATA": str(data)}
    command = r"""
$global:LASTEXITCODE=0
function docker {
    $global:LASTEXITCODE=0
    if ($args -contains 'ps') { return 'example' }
    if ($args -contains 'inspect') {
        return ('[{"Type":"bind","Source":"' + $env:TEST_BIND + '"}]')
    }
    if ($args -contains 'run') {
        if ($env:TEST_SOCKET_BAD -eq '1') { $global:LASTEXITCODE=1 }
        return
    }
}
. $env:TEST_SCRIPT -LibraryOnly
Assert-NoRunningDataMounts -DataPath $env:TEST_DATA -Image 'test-image'
"""

    shell = SHELL
    assert shell is not None

    def check(bind: str, bad: bool = False):
        return subprocess.run(
            [shell, "-NoProfile", "-Command", command],
            env=env | {"TEST_BIND": bind, "TEST_SOCKET_BAD": str(int(bad))},
            capture_output=True,
            text=True,
            timeout=30,
        )

    assert check("/var/run/docker.sock").returncode == 0
    assert check("/var/run/docker.sock", bad=True).returncode != 0
    assert check("/unmapped/linux/path").returncode != 0


@pytest.mark.skipif(not os.getenv("ILOC_UPDATE_TEST_IMAGE"), reason="Docker integration is opt-in")
def test_running_container_bind_through_junction_is_rejected(tmp_path: Path):
    data = tmp_path / "old" / "data"
    jobs = data / "jobs"
    jobs.mkdir(parents=True)
    junction = tmp_path / "alias"
    created = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(junction), str(data)],
        capture_output=True,
        text=True,
        timeout=20,
    )
    assert created.returncode == 0, created.stderr
    image = os.environ["ILOC_UPDATE_TEST_IMAGE"]
    container = ""
    try:
        container = subprocess.check_output(
            [
                "docker",
                "--context",
                "desktop-linux",
                "run",
                "-d",
                "--rm",
                "--network",
                "none",
                "--mount",
                f"type=bind,src={junction / 'jobs'},dst=/data,readonly",
                "--entrypoint",
                "sleep",
                image,
                "120",
            ],
            text=True,
            timeout=30,
        ).strip()
        shell = SHELL
        assert shell is not None
        env = os.environ | {"TEST_SCRIPT": str(SCRIPT), "TEST_DATA": str(data)}
        command = (
            "$ErrorActionPreference='Stop'; . $env:TEST_SCRIPT -LibraryOnly; "
            "Assert-NoRunningDataMounts -DataPath $env:TEST_DATA -Image $env:ILOC_UPDATE_TEST_IMAGE"
        )
        result = subprocess.run(
            [shell, "-NoProfile", "-Command", command],
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
        )
        assert result.returncode != 0
        assert "junction" in result.stderr.lower() or "running container" in result.stderr.lower()
    finally:
        if container:
            subprocess.run(
                ["docker", "--context", "desktop-linux", "stop", container],
                capture_output=True,
                check=True,
                timeout=30,
            )
        junction.rmdir()
