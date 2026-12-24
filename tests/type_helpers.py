from typing import Any, cast

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from i_love_open_converter.job_types import JobRecord


def require_job(job: JobRecord | dict[str, Any] | None) -> JobRecord:
    assert job is not None
    return cast(JobRecord, job)


def require_app(client: TestClient) -> FastAPI:
    assert isinstance(client.app, FastAPI)
    return client.app


def read_pixel(image: Image.Image, position: tuple[int, int]) -> tuple[int, ...]:
    value = image.getpixel(position)
    assert isinstance(value, tuple) and all(isinstance(channel, int) for channel in value)
    return tuple(int(channel) for channel in value)


def frame_count(image: Image.Image) -> int:
    count = getattr(image, "n_frames", None)
    assert isinstance(count, int)
    return count


def quantization(image: Image.Image) -> dict[int, list[int]]:
    tables = getattr(image, "quantization", None)
    assert isinstance(tables, dict)
    return cast(dict[int, list[int]], tables)


def gray_extrema(image: Image.Image) -> tuple[float, float]:
    values = image.getextrema()
    assert isinstance(values, tuple) and len(values) == 2
    low, high = values
    assert isinstance(low, (int, float)) and isinstance(high, (int, float))
    return float(low), float(high)
