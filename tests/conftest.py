from __future__ import annotations

import socket
import threading
import time
from contextlib import contextmanager
from io import BytesIO
from urllib.error import URLError
from urllib.request import urlopen

import pymupdf
import pytest
import uvicorn
from PIL import Image

from i_love_open_converter.config import Settings
from i_love_open_converter.main import create_app


@pytest.fixture
def serve_app():
    """Return a context manager that serves the app on a free local port."""

    @contextmanager
    def serve(settings):
        server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server_socket.bind(("127.0.0.1", 0))
        server_socket.listen(128)
        base_url = f"http://127.0.0.1:{server_socket.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(create_app(settings), log_level="critical"))
        thread = threading.Thread(
            target=server.run, kwargs={"sockets": [server_socket]}, daemon=True
        )
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                try:
                    with urlopen(f"{base_url}/", timeout=0.5) as response:
                        if response.status == 200:
                            break
                except (OSError, URLError):
                    time.sleep(0.05)
            else:
                pytest.fail("The local test server did not start within 10 seconds")
            yield base_url
        finally:
            server.should_exit = True
            thread.join(timeout=5)
            server_socket.close()

    return serve


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path / "data", max_file_size_mb=1, max_total_upload_mb=2)


@pytest.fixture
def jpeg_bytes():
    buffer = BytesIO()
    Image.new("RGB", (16, 12), (80, 120, 180)).save(buffer, format="JPEG")
    return buffer.getvalue()


@pytest.fixture
def pdf_bytes():
    document = pymupdf.open()
    for index in range(2):
        page = document.new_page(width=240, height=120)
        page.insert_text((30, 50), f"Test page {index + 1}")
    data = document.tobytes()
    document.close()
    return data
