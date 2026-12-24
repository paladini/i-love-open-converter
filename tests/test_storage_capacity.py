from __future__ import annotations

import errno
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from i_love_open_converter.api import uploads
from i_love_open_converter.main import create_app
from i_love_open_converter.worker import process_one_job


def _submit(client, jpeg_bytes):
    return client.post(
        "/api/jobs",
        data={"operation": "image.convert", "options": '{"format":"PNG"}'},
        files={"files": ("private.jpg", jpeg_bytes, "image/jpeg")},
    )


@pytest.mark.parametrize("stage", ["preflight", "directory", "write", "database"])
def test_full_storage_rejects_without_leaking_and_recovers(
    settings, jpeg_bytes, monkeypatch, stage
):
    def full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "private.jpg")

    def database_full(*args, **kwargs):
        error = sqlite3.OperationalError("private.jpg")
        error.sqlite_errorcode = sqlite3.SQLITE_FULL
        raise error

    with TestClient(create_app(settings)) as client:
        with monkeypatch.context() as patch:
            if stage == "preflight":
                patch.setattr(uploads.shutil, "disk_usage", lambda _: SimpleNamespace(free=131072))
            elif stage == "directory":
                original = Path.mkdir

                def mkdir(path, *args, **kwargs):
                    if path.name == "input":
                        full()
                    return original(path, *args, **kwargs)

                patch.setattr(Path, "mkdir", mkdir)
            elif stage == "write":
                original_open = Path.open

                def open_file(path, *args, **kwargs):
                    if path.name == "0_private.jpg":
                        full()
                    return original_open(path, *args, **kwargs)

                patch.setattr(Path, "open", open_file)
            else:
                patch.setattr(uploads, "create_job", database_full)
            client.headers["Accept-Language"] = "pt-BR" if stage == "preflight" else "en"
            response = _submit(client, jpeg_bytes)
        expected = "Espaço insuficiente" if stage == "preflight" else "The server is low"
        assert expected in response.json()["error"]["message"]
        assert response.status_code == 507
        assert response.json()["error"]["code"] == "insufficient_storage"
        assert "private.jpg" not in response.text
        assert not any(settings.jobs_dir.iterdir())
        assert not process_one_job(settings)
        assert _submit(client, jpeg_bytes).status_code == 202
        assert process_one_job(settings)


def test_permission_error_is_not_reported_as_full_disk(settings, jpeg_bytes, monkeypatch):
    with TestClient(create_app(settings)) as client:

        def denied(*args, **kwargs):
            raise PermissionError(errno.EACCES, "denied")

        monkeypatch.setattr(uploads, "create_job", denied)
        with pytest.raises(PermissionError):
            _submit(client, jpeg_bytes)
        assert not any(settings.jobs_dir.iterdir())
