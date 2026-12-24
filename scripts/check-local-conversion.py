"""Check a running local Compose install with a synthetic, single-pixel PNG."""

import base64
import json
import time
from urllib.request import ProxyHandler, Request, build_opener
from uuid import UUID

BASE = "http://127.0.0.1:8080"
PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGP4z8AAAAMBAQDJ/pLvAAAAAElFTkSuQmCC"
)


def main() -> None:
    opener = build_opener(ProxyHandler({}))
    body = (
        b'--local\r\nContent-Disposition: form-data; name="operation"\r\n\r\nimage.convert\r\n'
        b'--local\r\nContent-Disposition: form-data; name="options"\r\n\r\n{"format":"JPEG"}\r\n'
        b'--local\r\nContent-Disposition: form-data; name="files"; filename="pixel.png"\r\n'
        b"Content-Type: image/png\r\n\r\n" + PNG + b"\r\n--local--\r\n"
    )
    request = Request(
        BASE + "/api/jobs", body, {"Content-Type": "multipart/form-data; boundary=local"}
    )
    with opener.open(request, timeout=10) as response:
        job_id = UUID(json.load(response)["job_id"])
    status = f"{BASE}/api/jobs/{job_id}"
    for _ in range(30):
        with opener.open(status, timeout=5) as response:
            state = json.load(response)["state"]
        if state == "failed":
            raise RuntimeError("Conversion failed")
        if state == "succeeded":
            with opener.open(status + "/download", timeout=5) as response:
                if response.read(3) != b"\xff\xd8\xff":
                    raise RuntimeError("Invalid JPEG")
            return
        time.sleep(1)
    raise TimeoutError("Conversion did not finish")


if __name__ == "__main__":
    main()
