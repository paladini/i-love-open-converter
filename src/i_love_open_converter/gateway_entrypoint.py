"""Start only an image that implements this Compose gateway contract."""

import os
import sys

from . import gateway_scheme  # noqa: F401  # noqa: fail closed when gateway support is missing
from .config import get_settings


def main() -> None:
    settings = get_settings()
    if not isinstance(settings.allow_url_capture, bool):
        raise RuntimeError("Image lacks the URL capture policy required by this Compose file")
    if sys.argv[1:] == ["web"]:
        os.execv(
            "/app/.venv/bin/uvicorn",
            ["uvicorn", "i_love_open_converter.main:app", "--host", "0.0.0.0", "--port", "8080"],
        )
    if sys.argv[1:] == ["worker"]:
        os.execv(sys.executable, [sys.executable, "-m", "i_love_open_converter.worker"])
    raise SystemExit("Expected web or worker")


if __name__ == "__main__":
    main()
