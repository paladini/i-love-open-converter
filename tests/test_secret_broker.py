from __future__ import annotations

import os
import socket
import stat
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import pytest

from i_love_open_converter.secret_broker import (
    CredentialBroker,
    CredentialCapacityError,
    remove_legacy_password_sidecars,
    request_credentials,
)


def _socket_path() -> Path:
    if os.name == "nt" and not hasattr(socket, "AF_UNIX"):
        return Path(rf"\\.\pipe\LOCAL\ioc-{uuid4().hex}")
    return Path(tempfile.gettempdir()) / f"ioc-{uuid4().hex[:12]}" / "broker.sock"


def test_credentials_are_consumed_once_and_kept_in_memory():
    socket_path = _socket_path()
    broker = CredentialBroker(socket_path)
    job_id = str(uuid4())
    try:
        broker.start()
        broker.register(job_id, {"pdf_passwords": ["first", "second"]})

        assert request_credentials(broker.socket_path, job_id) == {
            "pdf_passwords": ["first", "second"]
        }
        assert request_credentials(broker.socket_path, job_id) is None
    finally:
        broker.close()
        if os.name != "nt":
            socket_path.parent.rmdir()


def test_credentials_expire_and_pending_capacity_is_bounded():
    socket_path = _socket_path()
    broker = CredentialBroker(socket_path, ttl_seconds=0.08, max_entries=1)
    first_job = str(uuid4())
    second_job = str(uuid4())
    try:
        broker.start()
        broker.register(first_job, {"password": "first"})
        with pytest.raises(CredentialCapacityError):
            broker.register(second_job, {"password": "second"})
        deadline = time.monotonic() + 1
        while time.monotonic() < deadline:
            with broker._entries_lock:
                if first_job not in broker._entries:
                    break
            time.sleep(0.01)
        assert first_job not in broker._entries
        broker.register(second_job, {"password": "second"})
        assert request_credentials(broker.socket_path, first_job) is None
        assert request_credentials(broker.socket_path, second_job) == {"password": "second"}
    finally:
        broker.close()
        if os.name != "nt":
            socket_path.parent.rmdir()


@pytest.mark.skipif(os.name == "nt", reason="POSIX socket permissions are not available on Windows")
def test_credential_socket_has_private_directory_and_socket_permissions():
    socket_path = _socket_path()
    broker = CredentialBroker(socket_path)
    try:
        broker.start()
        assert stat.S_IMODE(socket_path.parent.stat().st_mode) == 0o700
        assert stat.S_IMODE(socket_path.stat().st_mode) == 0o600
    finally:
        broker.close()
        if os.name != "nt":
            socket_path.parent.rmdir()


def test_legacy_password_sidecars_are_removed_without_reading_them(tmp_path):
    job_dir = tmp_path / str(uuid4())
    job_dir.mkdir()
    sidecar = job_dir / "secret"
    sidecar.write_text("plaintext password", encoding="utf-8")

    assert remove_legacy_password_sidecars(tmp_path) == 1
    assert not sidecar.exists()


def test_legacy_sidecar_cleanup_errors_are_sanitized(tmp_path, monkeypatch):
    job_dir = tmp_path / str(uuid4())
    job_dir.mkdir()
    sidecar = job_dir / "secret"
    sidecar.write_text("do-not-disclose", encoding="utf-8")
    original_unlink = type(sidecar).unlink

    def fail_secret_unlink(path, *args, **kwargs):
        if path.name == "secret":
            raise PermissionError("do-not-disclose")
        return original_unlink(path, *args, **kwargs)

    monkeypatch.setattr(type(sidecar), "unlink", fail_secret_unlink)
    with pytest.raises(
        RuntimeError, match="Could not remove a legacy PDF credential file"
    ) as error:
        remove_legacy_password_sidecars(tmp_path)
    assert "do-not-disclose" not in str(error.value)
