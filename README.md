# I Love Open Converter

**A private, self-hosted toolkit for everyday PDF and image tasks.**

Upload a file, choose a tool, and download the result from a simple web
interface. Processing and file storage stay on your own server.

<p align="center">
  <img src="docs/screenshots/home.jpg" alt="I Love Open Converter home page with the heart mark and PDF and image tool catalog" width="100%">
</p>
<p align="center">
  <img src="docs/screenshots/image-compress-result.jpg" alt="Image compression result: a synthetic landscape converted to JPG and reduced by 86 percent" width="49%">
  <img src="docs/screenshots/pdf-page-numbers-result.jpg" alt="PDF page numbering options and the completed numbered.pdf result" width="49%">
</p>

<p align="center">
  <a href="README.pt-BR.md">Português (Brasil)</a> ·
  <a href="https://github.com/paladini/i-love-open-converter/releases">Releases</a> ·
  <a href="https://github.com/paladini/i-love-open-converter/pkgs/container/i-love-open-converter">Container image</a> ·
  <a href="CONTRIBUTING.md">Contributing</a> ·
  <a href="SUPPORT.md">Support</a> ·
  <a href="SECURITY.md">Security</a> ·
  <a href="CHANGELOG.md">Changelog</a>
</p>

<p align="center">
  <a href="https://github.com/paladini/i-love-open-converter/releases/latest"><img alt="Latest release" src="https://img.shields.io/github/v/release/paladini/i-love-open-converter?display_name=tag"></a>
  <a href="LICENSE"><img alt="AGPL-3.0 license" src="https://img.shields.io/github/license/paladini/i-love-open-converter"></a>
  <a href="https://github.com/paladini/i-love-open-converter/pkgs/container/i-love-open-converter"><img alt="Container image on GHCR" src="https://img.shields.io/badge/container-GHCR-2496ED?logo=github"></a>
</p>

I Love Open Converter is a free, self-hosted toolkit for everyday PDF and image workflows. Choose a tool, upload a file, and download the result from your own server.

## Features

The feature list below describes the `full` profile. Choose `images` for the
complete image tool set, `pdf` for PDF and document workflows, or build
`custom` from selected capability packs. The
[deployment profile guide](docs/deployment-profiles.md) explains what each
profile includes and how to use it with Compose.

All three canonical profiles are built and smoke-tested for `linux/amd64` and
`linux/arm64`. The table shows their CI-measured compressed OCI payload in
decimal megabytes:

| Profile | `linux/amd64` | `linux/arm64` |
| --- | ---: | ---: |
| **full** | 1,062 MB | 996 MB |
| **images** | 407 MB | 375 MB |
| **pdf** | 866 MB | 808 MB |

On these builds, `images` is about 62% smaller than `full`; `pdf` is about
18–19% smaller. See the
[profile matrix](docs/architecture/feature-profile-matrix.md) for exact byte
counts and the measurement method.

- **PDF:** compress and rotate batches, visually select, reorder, and organize up to 1,000 pages, extract selected pages into one PDF or a per-page ZIP (up to 1,000 pages), add content, edit selectable text, sign with a PKCS#12 certificate, merge, split by ranges, secure, OCR, summarize, translate, compare, redact, and convert PDFs.
- **Image to PDF:** choose A4, Letter, or image dimensions, orientation, and standard or no margins. Image-sized pages have a 3 pt minimum dimension for Acrobat compatibility; the full image fits without cropping or changing its aspect ratio. A forced orientation may leave whitespace. A4, automatic orientation, and standard margins remain the defaults.
- **Images:** convert, compress, resize, crop, scan pages into PDFs with automatic or manual crop and color cleanup, edit, watermark, remove backgrounds, blur faces or plates, and more.
- **Documents and web:** convert Office files, render HTML pages, and export PDFs to Markdown or spreadsheets.
- **Guided journeys:** start from task shortcuts, search the catalog, and continue with compatible tools. Supported results pass between tools in the same browser without another server-side copy.
- **Page numbers:** number all pages or a selected range, skip front matter, and alternate placement for facing pages.

Supported formats depend on the selected tool. Processing stays on your server; the bundled PDF summarizer runs locally.

<details>
<summary>Supported formats and limits</summary>

### Formats and limits

| Input | Operation | Output |
| --- | --- | --- |
| JPEG, PNG, static GIF, WebP, BMP, TIFF | Generic image conversion | JPEG, PNG, WebP, or one-frame static GIF per input |
| JPEG (.jpg, .jpeg) | Convert to PNG or create an animated GIF from ordered JPEGs | PNG or animated GIF |
| SVG (.svg) | Convert static SVG locally | JPEG, PNG, or WebP |
| PSD (.psd) | Convert flattened image locally | JPEG, PNG, or WebP |
| HEIC, HEIF, HIF | Convert one static image locally | JPEG |
| Camera RAW (.3fr, .ari, .arw, .bay, .cap, .cr2, .cr3, .crw, .dcr, .dcs, .dng, .drf, .eip, .erf, .fff, .gpr, .iiq, .k25, .kdc, .mdc, .mef, .mos, .mrw, .nef, .nrw, .orf, .pef, .ptx, .raf, .raw, .rw2, .rwl, .sr2, .srf, .srw) | Develop locally; camera support varies | JPEG; up to 100 MiB per file |
| Unencrypted PDF; password-protected PDF for merge, split, or organize | Merge, split, organize (enter a password for each protected file); add content or edit selectable text, secure, OCR, translate, repair, compare and redact require unencrypted input | PDF |
| PDF with selectable text | Convert to editable Office documents | DOCX, PPTX, or XLSX |
| Scanned PDF (up to 20 pages) | Optional local OCR for Word, Excel, Markdown, summary, or translation | DOCX, XLSX, ZIP, TXT, or PDF; OCR accuracy varies |
| PDF | Export to Markdown or extract embedded images | ZIP archive |
| Word, PowerPoint, Excel | Convert to PDF | PDF |
| HTML (.html, .htm) or public URL | HTML to PDF | PDF |
| HTML (.html, .htm) or public URL | HTML to images | ZIP archive |
| JPEG, PNG, WebP, BMP, TIFF | Scan to PDF with per-page crop, rotation, and color, grayscale, or black-and-white preview; A4, Letter, or image-sized pages; automatic, portrait, or landscape orientation; standard or no margins | PDF; up to 40 megapixels and 16,000 pixels per side |

Per-job defaults: 100 MB per file, 500 MB per request, 10 files, and 24-hour retention.
Passwords for PDF merge, split, and organize are checked before queueing and sent once to the worker through a short-lived local in-memory broker. They are not stored in job metadata, files, or logs. If the service restarts before processing begins, submit the files and passwords again.
</details>

## Quick start with Docker

Requirements: Docker Engine and Docker Compose v2.

```sh
git clone https://github.com/paladini/i-love-open-converter.git
cd i-love-open-converter
cp .env.example .env
mkdir -p data
docker compose up -d
```

Open <http://127.0.0.1:8080>. Compose binds the unauthenticated web service to the Docker host's loopback address by default. The web app and worker run as separate services, and data stays in `./data`. On Windows PowerShell, use `Copy-Item .env.example .env` and `New-Item -ItemType Directory -Force data`.

For access from a trusted LAN, set `APP_BIND_ADDRESS` in `.env` to a specific private address assigned to the Docker host, for example `APP_BIND_ADDRESS=192.168.1.20`, and restrict access with the host firewall. A reverse proxy process running directly on the Docker host can use `http://127.0.0.1:8080` as its upstream. A proxy container attached to the same Compose network can use `http://web:8080` (see [Docker Compose networking](https://docs.docker.com/compose/how-tos/networking/)); this route does not depend on the published host port. For a proxy on another host, bind to the Docker host's private address and allow only the proxy through the firewall. Avoid `0.0.0.0` unless access from every host interface is intentional. Docker Engine versions older than 28.0.0 have a documented same-layer-2 caveat for localhost-published ports; see [SECURITY.md](SECURITY.md).

The app reports when the conversion worker is unavailable; jobs waiting in the queue are kept on this server and start when it returns. Check the worker's Compose health with `docker compose ps worker`, or query `http://127.0.0.1:8080/api/worker-status`. The web `/healthz` endpoint checks web/database liveness separately.

## Limits and privacy

- Defaults: 100 MB per file, 500 MB per request, 10 files per job, and 24-hour retention. Change settings in `.env`.
- URL capture supports bounded public HTTP(S) resources only; JavaScript and login pages are unsupported. The worker processes files offline.
- PDF signing includes visual marks and PKCS#12 certificate-backed digital signatures. The checker reports cryptographic integrity, detectable changes, and local certification-policy analysis, which can differ between validators. It does not evaluate certificate trust, revocation, or trusted time. Visual marks are appearances only. Review redactions and generated summaries before sharing.
- No accounts, third-party analytics, or telemetry are built in. Keep the app on a trusted network or behind an authenticated proxy.

Use `docker compose ps`, `docker compose logs -f web worker`, and `docker compose down` to inspect, troubleshoot, and stop the services without deleting its files.

<details>
<summary>Configuration defaults</summary>

| Setting | Default |
| --- | --- |
| `APP_BIND_ADDRESS` | `127.0.0.1` |
| `APP_PORT` | `8080` |
| `IMAGE_TAG` | `1.6.2` |
| `MAX_FILE_SIZE_MB` | `100` |
| `MAX_TOTAL_UPLOAD_MB` | `500` |
| `MAX_FILES_PER_JOB` | `10` |
| `JOB_RETENTION_HOURS` | `24` |
| `WORKER_POLL_SECONDS` | `1` |
| `PUID` | `1000` |
| `PGID` | `1000` |

Copy [`.env.example`](.env.example) to `.env` before changing settings.
`IMAGE_TAG` selects the same image for the web service and worker; the other
settings configure runtime limits and behavior. See the
[deployment profile guide](docs/deployment-profiles.md) to select or build a
different profile.
</details>

## Development

Requires Python 3.14 and [uv](https://docs.astral.sh/uv/).

```sh
uv sync --all-groups
uv run playwright install chromium
uv run uvicorn i_love_open_converter.main:app --app-dir src --reload
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for development guidance. Licensed under [AGPL-3.0](LICENSE).
