from __future__ import annotations

import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from i_love_open_converter import database, worker
from i_love_open_converter.database import initialize, record_worker_heartbeat, worker_is_available


def test_worker_heartbeat_is_unavailable_when_missing_or_stale(settings):
    settings.prepare()
    initialize(settings.database_path)
    now = datetime(2026, 12, 18, 12, 0, 0, tzinfo=UTC)

    assert not worker_is_available(settings.database_path, now=now)
    record_worker_heartbeat(settings.database_path, now=now)
    assert worker_is_available(settings.database_path, now=now)
    assert worker_is_available(settings.database_path, now=now + timedelta(seconds=20))
    assert not worker_is_available(settings.database_path, now=now + timedelta(seconds=21))


def test_long_running_job_keeps_worker_heartbeat_fresh(settings, monkeypatch):
    settings.prepare()
    initialize(settings.database_path)
    monkeypatch.setattr(database, "WORKER_HEARTBEAT_TIMEOUT_SECONDS", 0.1)
    monkeypatch.setattr(worker, "WORKER_HEARTBEAT_INTERVAL_SECONDS", 0.01)
    job_started = threading.Event()
    finish_job = threading.Event()
    shutdown = threading.Event()

    def run_long_job(_settings):
        job_started.set()
        finish_job.wait(timeout=2)
        shutdown.set()
        return True

    monkeypatch.setattr(worker, "process_one_job", run_long_job)
    worker_thread = threading.Thread(
        target=worker.run_worker,
        args=(settings,),
        kwargs={"stop_event": shutdown},
        daemon=True,
    )
    worker_thread.start()
    try:
        assert job_started.wait(timeout=2)
        time.sleep(0.25)
        assert not finish_job.is_set()
        assert worker_is_available(settings.database_path)
    finally:
        finish_job.set()
        shutdown.set()
        worker_thread.join(timeout=2)
    assert not worker_thread.is_alive()


def test_compose_worker_healthcheck_preserves_network_isolation():
    compose_path = Path(__file__).resolve().parents[1] / "compose.yaml"
    compose = compose_path.read_text(encoding="utf-8")
    worker_compose = compose.split("\n  worker:\n", maxsplit=1)[1]

    assert "network_mode: none" in worker_compose
    assert "healthcheck:" in worker_compose
    assert "worker_is_available" in worker_compose
