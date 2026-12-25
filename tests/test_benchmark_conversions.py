from __future__ import annotations

import json
import sys
from copy import deepcopy
from io import BytesIO
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.benchmark_conversions import fixtures, regressions, summarize  # noqa: E402


def test_synthetic_workloads_decode():
    samples = fixtures()
    with Image.open(BytesIO(samples["jpeg"][2][1])) as photo:
        assert photo.size == (1280, 960)
    with pymupdf.open(stream=samples["pdf"][2][1], filetype="pdf") as document:
        assert document.page_count == 6


def test_percentiles_use_nearest_rank_without_reordering_raw_measurements():
    times = list(range(30, 0, -1))
    assert summarize(times) == {"p50_ms": 15, "p95_ms": 29}
    assert times[0] == 30


def test_regressions_flag_only_increases_over_ten_percent():
    base = {
        "input_bytes": {"jpeg": 10, "pdf": 10},
        "cold_seconds": 10,
        "jpeg": {"p95_ms": 100, "samples_ms": [100]},
        "pdf": {},
        "mixed": {},
        "web": {"rss_bytes": 100, "/tmp_bytes": 0},
        "worker": {},
    }
    current = deepcopy(base)
    current.update(cold_seconds=11, jpeg={"p95_ms": 111}, web={"rss_bytes": 95, "/tmp_bytes": 1})
    assert regressions(current, base) == ["jpeg.p95_ms", "web./tmp_bytes"]
    current.update(input_bytes={"jpeg": 20})
    with pytest.raises(ValueError, match="different fixture"):
        regressions(current, base)


@pytest.mark.parametrize("profile", ["essentials", "full"])
def test_published_latency_summaries_match_all_raw_samples(profile):
    report = json.loads(
        (ROOT / "docs" / "benchmarks" / f"{profile}.json").read_text(encoding="utf-8")
    )
    for group in ("jpeg", "pdf", "mixed"):
        values = report[group]["samples_ms"]
        assert len(values) == 30
        assert min(values) > 0
        assert summarize(values).items() <= report[group].items()
    assert regressions(report, report) == []
