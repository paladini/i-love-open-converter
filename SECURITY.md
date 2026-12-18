# Security policy

## Supported releases

Security fixes are made against the latest release. Older releases may not receive fixes; upgrade to the latest image or release before reporting an issue.

## Report a vulnerability privately

Use GitHub's **Report a vulnerability** action on the repository's Security tab. Do not report vulnerabilities in public issues, discussions, or pull requests. If private reporting is unavailable, contact the maintainers through [GitHub](https://github.com/paladini) without publishing exploit details.

Please include the affected version or image tag, deployment profile, host OS and architecture, the operation involved, impact, and safe reproduction details. Never attach private source documents, credentials, or unrelated personal data.

## Security model

This is a self-hosted file-processing application. The web service is unauthenticated by default, and Compose publishes it on the Docker host's loopback address (`127.0.0.1`) by default. Docker Engine releases older than 28.0.0 have a documented caveat where hosts on the same layer-2 segment may still reach ports published to localhost; do not treat loopback publishing as a complete network boundary on those versions. Keep Docker Engine current and use host firewall rules where network isolation matters. For intentional access from a trusted LAN or a reverse proxy on another host, set `APP_BIND_ADDRESS` to a specific private address assigned to the Docker host and restrict the firewall to trusted clients. A reverse proxy on the same host can use `http://127.0.0.1:8080` without widening the bind. Uploaded files, job metadata, and results are stored on the host in the configured data directory until retention cleanup. Workers process files locally and run without network access. Public URL conversion is an explicit exception: the web process fetches bounded public HTTP(S) pages and static assets, while blocking non-public destinations. See the README for operational limits. No hosted processing or analytics is used.

These boundaries do not replace access control at the operator's reverse proxy or network edge.
