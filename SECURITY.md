# Security policy

## Supported releases

Security fixes are made against the latest release. Older releases may not receive fixes; upgrade to the latest image or release before reporting an issue.

## Report a vulnerability privately

Use GitHub's **Report a vulnerability** action on the repository's Security tab. Do not report vulnerabilities in public issues, discussions, or pull requests. If private reporting is unavailable, contact the maintainers through [GitHub](https://github.com/paladini) without publishing exploit details.

Please include the affected version or image tag, deployment profile, host OS and architecture, the operation involved, impact, and safe reproduction details. Never attach private source documents, credentials, or unrelated personal data.

## Security model

This is a self-hosted file-processing application. The service is unauthenticated by default, and Compose publishes its gateway on the Docker host's loopback address (`127.0.0.1`) by default. Docker Engine releases older than 28.0.0 have a documented caveat where hosts on the same layer-2 segment may still reach ports published to localhost; do not treat loopback publishing as a complete network boundary on those versions. See Docker's [port-publishing documentation](https://docs.docker.com/engine/network/port-publishing/) and keep Docker Engine current. Use host firewall rules where network isolation matters. For intentional access from a trusted LAN or a reverse proxy on another host, set `APP_BIND_ADDRESS` to a specific private address assigned to the Docker host and restrict the firewall to trusted clients. A reverse proxy process running directly on the host can use `http://127.0.0.1:8080`. A container explicitly attached to the private Compose network can reach `http://web:8080`; attaching services changes what web can reach. See [Docker Compose networking](https://docs.docker.com/compose/how-tos/networking/) for service-name routing. The worker attempts to remove uploaded inputs from the host after recording success or failure. Retention cleanup removes job metadata, results and any remaining uploads from the configured data directory. This is ordinary file deletion and does not guarantee secure erasure. Workers process files locally and run without network access. By default web is on an internal Docker network without a default external route. An unprivileged gateway is attached to that network and an ingress network, forwarding only to web. Public URL conversion is disabled by default. Setting `ALLOW_URL_CAPTURE=1` and enabling the URL-access Compose overlay attaches web to ingress, allowing it to fetch bounded public HTTP(S) pages and static assets while blocking non-public destinations. The host, gateway, Docker configuration and attached containers remain separate trust boundaries. The web service accepts a forwarded scheme only from the Docker gateway address. Docker DNS and attached services remain trust boundaries. For TLS termination use compose.https-proxy.yaml only when the gateway is restricted to that trusted TLS proxy. The gateway replaces client-supplied scheme headers with the configured scheme. The Compose isolation marker catches a mismatched URL configuration; it does not inspect or enforce the Docker network. Gateway access and error logs are disabled to avoid recording job links; use service health and web/worker logs when troubleshooting. The published 1.9.1 ZIP uses the earlier direct web network. See the README for operational limits. No hosted processing or analytics is used.

These boundaries do not replace access control at the operator's reverse proxy or network edge.

## Result expiry and early deletion

Treat job URLs as private bearer links. Anyone with a link and access to
the server can read the result until its server-reported `expires_at`.
Expiry is checked on reads even if the worker is offline. Downloads already
in progress can finish.

The submission response sets a separate HttpOnly, SameSite=Strict session
cookie scoped to that job. Only its digest is stored in SQLite. Keep cookies
out of proxy logs. Use HTTPS on shared networks and a dedicated host.
Clearing cookies loses the ability to delete early. The browser sends
`DELETE /api/jobs/{job_id}` with that cookie and `X-Delete-Result: 1`.
The server revokes access first. HTTP 204 indicates removal and HTTP 202
means cleanup will retry, for example when Windows has an open file handle.
This does not erase backups, prior downloads or copies outside the service.
