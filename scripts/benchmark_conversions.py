"""Measure a local Linux image using disposable Compose services and synthetic uploads."""

from __future__ import annotations

import argparse
import json
import math
import random
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx2
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
# Measure the application process directly, excluding the monitor and health checks.
MONITOR = """
import json, os, select, sys
from pathlib import Path
pid = Path('/proc/1/task/1/children').read_text().split()[0]
status = Path('/proc') / pid / 'status'
peaks = {}
def peak(key, value):
    peaks[key] = max(peaks.get(key, 0), value)
while True:
    for line in status.read_text().splitlines():
        if line.startswith('VmHWM:'):
            peak('rss_bytes', int(line.split()[1]) * 1024)
    for path in ['/tmp', '/data']:
        fs = os.statvfs(path)
        peak(path + '_bytes', (fs.f_blocks - fs.f_bfree) * fs.f_frsize)
    if select.select([sys.stdin], [], [], 0.05)[0]:
        print(json.dumps(peaks))
        break
"""

# Refuse to allocate on any filesystem except our small, private tmpfs.
PRESSURE = """
import os
from pathlib import Path
fs = os.statvfs('/data')
if not any(' /data tmpfs ' in line for line in Path('/proc/mounts').read_text().splitlines()):
    raise RuntimeError('Expected a tmpfs data directory')
if fs.f_blocks * fs.f_frsize != 256 * 1024**2:
    raise RuntimeError('Expected the 256 MiB benchmark filesystem')
with open('/data/pressure', 'xb') as target:
    os.posix_fallocate(target.fileno(), 0, fs.f_bavail * fs.f_frsize - 128 * 1024)
"""


def fixtures():
    pixels = random.Random(142).randbytes(1280 * 960)
    photo = Image.frombytes("L", (1280, 960), pixels).convert("RGB")
    jpeg = BytesIO()
    photo.save(jpeg, "JPEG", quality=85)
    pdf = BytesIO()
    page = photo.resize((384, 288))
    page.save(pdf, "PDF", save_all=True, append_images=[page] * 5)
    return {
        "jpeg": ("image.convert", {"format": "PNG"}, ("test.jpg", jpeg.getvalue(), "image/jpeg")),
        "pdf": ("pdf.rotate", {"degrees": 90}, ("test.pdf", pdf.getvalue(), "application/pdf")),
    }


def run(*command: str) -> str:
    return subprocess.check_output(command, text=True, timeout=210).strip()


@contextmanager
def stack(image: str):
    # Never read a local .env, reuse an existing project, mount user folders or pull images.
    project = f"iloc-bench-{uuid4().hex}"
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        source = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        source = source.replace("./data:/data", "benchmark_data:/data")
        source = source.replace(
            '"${APP_BIND_ADDRESS:-127.0.0.1}:${APP_PORT:-8080}:8080"', '"127.0.0.1::8080"'
        )
        source += """
  benchmark_data:
    driver: local
    driver_opts:
      type: tmpfs
      device: tmpfs
      o: size=256m,uid=1000,gid=1000,mode=0700
"""
        path = root / "compose.yaml"
        path.write_text(source, encoding="utf-8")
        empty = root / "empty.env"
        empty.touch()
        compose = ["docker", "compose", "--env-file", str(empty), "-p", project, "-f", str(path)]
        config = json.loads(run(*compose, "config", "--format", "json"))
        for service in config["services"].values():
            if any(v["type"] != "volume" for v in service["volumes"]):
                raise RuntimeError("Unexpected mount in benchmark")
            service["image"] = image
            service["cpus"] = 2
            service["mem_limit"] = "3g"
            service["user"] = "1000:1000"
            service["environment"].update(WORKER_POLL_SECONDS="0.1", ALLOWED_OPERATIONS="")
        # Isolate web scratch measurements from unrelated overlay filesystem writes.
        config["services"]["web"]["tmpfs"] = ["/tmp:size=768m,mode=1777"]
        config["volumes"]["pdf_credential_ipc"]["driver_opts"]["o"] = (
            "size=1m,uid=1000,gid=1000,mode=0700"
        )
        path.write_text(json.dumps(config), encoding="utf-8")
        try:
            start = time.monotonic()
            run(*compose, "up", "-d", "--wait", "--wait-timeout", "180", "--pull", "never")
            cold = time.monotonic() - start
            endpoint = run(*compose, "port", "web", "8080")
            if not endpoint.startswith("127.0.0.1:"):
                raise RuntimeError("Expected loopback")
            with httpx2.Client(
                base_url=f"http://{endpoint}", trust_env=False, timeout=60
            ) as client:
                yield compose, client, cold, int(endpoint.split(":")[1])
        finally:
            run(*compose, "down", "-v", "--timeout", "5")


def submit(client, fixture):
    operation, options, file = fixture
    return client.post(
        "/api/jobs",
        data={"operation": operation, "options": json.dumps(options)},
        files={"files": file},
    )


def workload(client, samples, sequence, depth):
    durations = []
    for index in range(0, len(sequence), depth):
        pending = []
        for key in sequence[index : index + depth]:
            start = time.monotonic()
            status = submit(client, samples[key]).raise_for_status().json()["status_url"]
            pending.append((start, status))
        for start, status in pending:
            while True:
                job = client.get(status).raise_for_status().json()
                if job["state"] == "succeeded":
                    break
                if job["state"] == "failed" or time.monotonic() - start > 60:
                    raise RuntimeError(job)
                time.sleep(0.025)
            output = client.get(job["download_url"]).raise_for_status().content
            if not output.startswith((b"%PDF", b"\x89PNG")):
                raise RuntimeError("Unexpected output")
            durations.append(round((time.monotonic() - start) * 1000, 2))
    return durations


def summarize(times):
    ordered = sorted(times)
    return {f"p{p}_ms": ordered[math.ceil(len(times) * p / 100) - 1] for p in (50, 95)}


def resilience(compose, client, port, samples):
    execute = [*compose, "exec", "-T", "web", "python", "-c"]
    count = "from pathlib import Path; print(len(list(Path('/data/jobs').iterdir())))"
    before = int(run(*execute, count))
    # Cancel at transport level before the multipart body has completed.
    with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
        connection.sendall(
            b"POST /api/jobs HTTP/1.1\r\nHost: 127.0.0.1\r\nContent-Length: 1000000\r\n"
            b"Content-Type: multipart/form-data; boundary=bench\r\n\r\n"
            b'--bench\r\nContent-Disposition: form-data; name="files"; filename="x.jpg"\r\n\r\n'
            + samples["jpeg"][2][1][:64000]
        )
    workload(client, samples, ["pdf"], 1)
    interrupted_residue = int(run(*execute, count)) - before - 1
    run(*execute, PRESSURE)
    try:
        response = submit(client, samples["jpeg"])
    finally:
        run(*execute, "from pathlib import Path; Path('/data/pressure').unlink()")
    if response.status_code not in {500, 507}:
        raise RuntimeError(f"Unexpected pressure response: {response.status_code}")
    if response.status_code == 507:
        error = response.json()["error"]
        if error["code"] != "insufficient_storage" or "test.jpg" in response.text:
            raise RuntimeError("Unexpected storage error details")
    workload(client, samples, ["jpeg"], 1)
    return {
        "interrupted_upload_recovered": True,
        "interrupted_upload_extra_directories": interrupted_residue,
        "pressure_extra_directories": int(run(*execute, count)) - before - 2 - interrupted_residue,
        "pressure_http": response.status_code,
        "pressure_recovered": True,
    }


def regressions(current, baseline):
    """Return measurements over the 10% investigation threshold."""
    if current["input_bytes"] != baseline["input_bytes"]:
        raise ValueError("Cannot compare runs with different fixture sizes.")
    metrics = {"cold_seconds": (current["cold_seconds"], baseline["cold_seconds"])}
    for group in ("jpeg", "pdf", "mixed", "web", "worker"):
        for key, value in baseline[group].items():
            if key != "samples_ms":
                metrics[f"{group}.{key}"] = (current[group][key], value)
    return [name for name, (new, old) in metrics.items() if new * 10 > old * 11]


def benchmark(image, *, resilience_only=False):
    samples = fixtures()
    result = {
        "image": image,
        "image_id": run("docker", "image", "inspect", image, "--format", "{{.Id}}"),
        "docker_size": run("docker", "image", "ls", "--format", "{{.Size}}", image),
        "input_bytes": {key: len(value[2][1]) for key, value in samples.items()},
    }
    with stack(image) as (compose, client, cold, port):
        result["cold_seconds"] = round(cold, 3)
        if resilience_only:
            result["resilience"] = resilience(compose, client, port, samples)
            return result
        workload(client, samples, ["jpeg", "pdf"], 1)
        monitors = {
            name: subprocess.Popen(
                [*compose, "exec", "-T", name, "python", "-c", MONITOR],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            for name in ("web", "worker")
        }
        try:
            for label, sequence, depth in (
                ("jpeg", ["jpeg"] * 30, 1),
                ("pdf", ["pdf"] * 30, 1),
                ("mixed", ["jpeg", "pdf"] * 15, 3),
            ):
                times = workload(client, samples, sequence, depth)
                result[label] = {**summarize(times), "samples_ms": times}
                print(label, summarize(times), flush=True)
        finally:
            for name, monitor in monitors.items():
                output, _ = monitor.communicate(timeout=15)
                result[name] = json.loads(output)
        result["resilience"] = resilience(compose, client, port, samples)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("image")
    parser.add_argument("output", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--baseline", type=Path)
    modes.add_argument("--resilience-only", action="store_true")
    args = parser.parse_args()
    report = benchmark(args.image, resilience_only=args.resilience_only)
    if args.baseline:
        baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
        report["investigate"] = regressions(report, baseline)
        print("Investigate:", report["investigate"])
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    recovery = report["resilience"]
    if (
        recovery["pressure_http"] != 507
        or recovery["pressure_extra_directories"]
        or recovery["interrupted_upload_extra_directories"]
    ):
        raise SystemExit("Storage or cancellation check failed. See the saved report.")
