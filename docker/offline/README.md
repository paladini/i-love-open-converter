# Offline Essentials check

Run on a Linux Docker engine for amd64, from the repository root. The build
downloads dependencies, including the Chromium shell used only by the test.
The ephemeral test image must never be published as the product.

```sh
docker build --build-arg PROFILE=essentials -t iloc-essentials:ci .
docker build -f docker/offline/Dockerfile -t iloc-offline:ci .
docker run --rm --network none --shm-size=512m iloc-offline:ci
```

The check starts a separate web process, worker and headless browser in
one isolated network namespace with loopback only. It uses synthetic files
and temporary storage inside the container. It verifies a compressed image,
ordered PDF merge, both downloads, a malformed request, a disabled tool and
worker cleanup after advancing the jobs' expiry timestamps.

Playwright records browser requests and rejects unexpected origins, missing
local assets, WebSockets and page errors. Service workers are blocked. The
server and worker run under strace with descendant tracing. An attempted
IPv4 or IPv6 connection or addressed send fails the check even when the
call fails or the application catches the error. Unix sockets are allowed.
The test must fail if tracing is unavailable. Trace files stay inside the
disposable container.

This is a regression check for these workflows on Essentials. It does not
audit the host, Docker Desktop, browser extensions, reverse proxies or other
profiles. Compose normally isolates the worker and exposes the web service
on loopback, but does not block the web process from making outbound requests.
The test deliberately isolates all three processes after installation.
