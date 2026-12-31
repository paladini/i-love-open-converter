<h1 align="center">I Love Open Converter</h1>

<p align="center">
  <img
    src="docs/brand/media/exports/campaign-open-graph-en.png"
    alt="I Love Open Converter: free forever, open-source, self-hosted PDF and image tools."
    width="100%">
</p>

<p align="center">
  <strong>Looking for an iLovePDF alternative or an iLoveIMG alternative?
  I Love Open Converter is a free, open-source web app you run on your own
  server.</strong><br>
  Convert, compress, edit, and organize PDFs and images with Docker.
</p>

<p align="center">
  <a href="https://paladini.io/i-love-open-converter/">Product tour</a> ·
  <a href="README.pt-BR.md">Português (Brasil)</a> ·
  <a href="#quick-start-with-docker">Quick start</a> ·
  <a href="docs/alternative-to-ilovepdf-and-iloveimg.md">Alternative guide</a> ·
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

<p align="center">
  <img src="docs/screenshots/image-compress-result.jpg" alt="Image compression result: a synthetic landscape converted to JPG and reduced by 86 percent" width="49%">
  <img src="docs/screenshots/pdf-page-numbers-result.jpg" alt="PDF page numbering options and the completed numbered.pdf result" width="49%">
</p>

## A free, self-hosted alternative to iLovePDF and iLoveIMG

If you want common PDF and image tools without relying on a shared online
converter, this project gives you one web app to run with Docker on a server
you control. Files are processed by that server. The software is free under
AGPL-3.0, and the project has no subscription or per-file fee; you provide,
secure, and maintain the server, so hosting may still have a cost.

This is a self-hosted app, not a public converter service. It has no built-in
accounts, so keep it on a trusted network or put it behind an authenticated
proxy. See the [alternative guide](docs/alternative-to-ilovepdf-and-iloveimg.md)
for supported workflows and the setup trade-offs. This independent project is
not affiliated with iLovePDF or iLoveIMG.

## Features

- **PDFs:** merge, split, compress, rotate, organize, edit, sign, OCR,
  summarize, translate, compare, redact, and convert documents.
- **Images:** convert, compress, resize, crop, edit, add watermarks, remove
  backgrounds, manually blur image regions, and create PDFs from scanned pages.
- **Documents and web pages:** convert Office files, turn HTML pages into PDFs
  or images, and export PDFs to Markdown or spreadsheets.
- **Guided workflows:** find tools with task shortcuts or search, then pass
  supported results between tools in the same browser.
- **Page numbers:** number all pages or a selected range, skip front matter,
  and alternate placement for facing pages.

Supported formats depend on the selected tool. Processing stays on your
server; the bundled PDF summarizer runs locally.

<details>
<summary>Docker profiles and image sizes</summary>

Start with `essentials` for model-free conversion. Choose `full` for every tool, `images` for the complete image tool set, `pdf`
for PDF and document workflows, or build `custom` from selected capability
packs. The [deployment profile guide](docs/deployment-profiles.md) explains
what each profile includes and how to use it with Compose.

All four canonical profiles are built and smoke-tested for `linux/amd64` and
`linux/arm64`. These CI-measured image sizes are compressed OCI payloads in
decimal megabytes:

| Profile | `linux/amd64` | `linux/arm64` |
| --- | ---: | ---: |
| **essentials** | 108 MB | 107 MB |
| **full** | 1,063 MB | 997 MB |
| **images** | 407 MB | 375 MB |
| **pdf** | 867 MB | 809 MB |

In this 1.9.0 candidate build, Essentials was about 89–90% smaller than Full.

On these builds, `images` is about 62% smaller than `full`; `pdf` is about
18–19% smaller. See the
[profile matrix](docs/architecture/feature-profile-matrix.md) for exact byte
counts and the measurement method.
</details>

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
| HTML (.html, .htm) or public URL when enabled | HTML to PDF | PDF |
| HTML (.html, .htm) or public URL when enabled | HTML to images | ZIP archive |
| JPEG, PNG, WebP, BMP, TIFF | Scan to PDF with per-page crop, rotation, and color, grayscale, or black-and-white preview; A4, Letter, or image-sized pages; automatic, portrait, or landscape orientation; standard or no margins | PDF; up to 40 megapixels and 16,000 pixels per side |

Per-job defaults: 100 MB per file, 500 MB per request, 10 files, and 24-hour retention.
Passwords for PDF merge, split, and organize are checked before queueing and sent once to the worker through a short-lived local in-memory broker. They are not stored in job metadata, files, or logs. If the service restarts before processing begins, submit the files and passwords again.
</details>

## Quick start with Docker

For quick-start releases that include `Update.cmd`, Windows users can prepare an updated copy in a new folder. Finish queued work and keep the old folder as a backup. The updater downloads the requested release and its checksums from GitHub, stops the old services, copies `.env` and `data/` and changes only the pinned image version in the new copy. The checksum detects an altered download but is delivered by the same source as the ZIP. Before continuing, stop every other container, WSL process, sync tool and program that can write to the old folder, and keep them stopped until copying finishes. The updater cannot prevent a new writer from starting. If any writer runs during copying, discard the new copy and retry. Do not run both copies at the same time. If the new copy fails, stop it and start the old folder. Results created after the copy are not present in the old folder. Linux and macOS users can follow the manual upgrade and rollback guidance in the deployment guide.

**Start with Essentials** for everyday image conversion and compression, photo-to-PDF export, manual region blur, and PDF merging, splitting and editing. It includes no AI models, OCR, scanner or URL capture. The optional `images` profile includes a background removal model. Both `pdf` and `full` include OCR, summary and translation models. Public URL capture is disabled by default and requires an explicit network opt-in described below. `full` also includes background removal. [Compare profiles and plan upgrades](docs/deployment-profiles.md).


Fresh installations use `.env.essentials`. First use needs internet access to download the application and gateway images or, for a checkout marked `local-essentials`, build the application with downloaded dependencies. Existing installations should finish queued work before changing profiles. Bare version tags, `latest` and `.env.example` still select `full`.

The published 1.9.1 ZIP uses the earlier direct web port. This Compose file requires an image with gateway support. Existing 1.9.1 IMAGE_TAG values will fail to start. For a source checkout set IMAGE_TAG=local-essentials to build the matching image, or choose a later release explicitly once available. The gateway and network instructions below apply to this checkout and future releases that include them.

### Windows without Git

1. Start Docker Desktop in Linux containers mode. Download the [1.9.1 quick-start ZIP](https://github.com/paladini/i-love-open-converter/releases/download/v1.9.1/i-love-open-converter-1.9.1-quick-start.zip). Extract the entire folder, including hidden files, to a private, writable location outside cloud sync. For other versions, check their [release page](https://github.com/paladini/i-love-open-converter/releases) for a quick-start ZIP or use the source archive if it includes the launchers.
2. Double-click **Start.cmd**. Once the web app and worker are healthy, your browser opens automatically.
3. Double-click **Stop.cmd** when done. Closing the browser leaves the services running. Stopping preserves `data` and `.env`.

The shortcuts use Docker Desktop's `desktop-linux` context and force local access on `127.0.0.1`. Use a dedicated folder for this installation. To change a busy port, edit `APP_PORT` in `.env` and start again. The launcher preserves existing settings. To opt into all tools before the first start, use `Copy-Item .env.example .env`.

### Terminal (Linux, macOS or WSL)

From the extracted release folder, run `sh converter.sh`. It starts Docker Compose on loopback and opens your browser when ready. Run `sh converter.sh stop` to stop both services while keeping files. Use a local Docker socket and your regular user. Existing `.env` settings are preserved. For a headless machine set `ILOC_NO_BROWSER=1`.

Requirements: Docker Engine and Docker Compose v2.

```sh
git clone https://github.com/paladini/i-love-open-converter.git &&
cd i-love-open-converter &&
cp .env.essentials .env &&
sed -i.bak "s/^IMAGE_TAG=.*/IMAGE_TAG=local-essentials/" .env &&
docker build --build-arg PROFILE=essentials -t ghcr.io/paladini/i-love-open-converter:local-essentials . &&
mkdir -p data &&
docker compose up -d --wait
```

Open <http://127.0.0.1:8080>. Compose binds the unauthenticated gateway to the Docker host's loopback address by default. The web app uses a Docker internal network with no default external route, and the worker uses no network. The gateway is attached to both networks and forwards only to the web service. These boundaries do not isolate your host or browser, and containers or host services you attach may still be reachable. Data stays in `./data`.

For the optional URL capture in Full or PDF, set `ALLOW_URL_CAPTURE=1` in `.env`. The launchers detect this setting and explicitly attach web to a network with outbound access. When using Compose directly, run `docker compose -f compose.yaml -f compose.url-access.yaml up -d --wait`. Using the base file alone with URL capture enabled fails at startup with a message. The gateway needs its image downloaded once. Cached restart works without downloading it again.

For a trusted TLS reverse proxy, start with `docker compose -f compose.yaml -f compose.https-proxy.yaml up -d --wait`. Restrict the gateway so only that TLS proxy can reach it. The gateway overwrites forwarded scheme headers; the web service trusts only the Docker gateway address for this header. The local HTTP launcher uses HTTP cookies and does not select this overlay.

For access from a trusted LAN, set `APP_BIND_ADDRESS` in `.env` to a specific private address assigned to the Docker host, for example `APP_BIND_ADDRESS=192.168.1.20`, and restrict access with the host firewall. A reverse proxy process running directly on the Docker host can use `http://127.0.0.1:8080` as its upstream. A proxy container attached to the Compose ingress network can use `http://gateway:8080`; one explicitly attached to the private network can use `http://web:8080`. Attaching other containers changes the privacy boundary. For a proxy on another host, bind to the Docker host's private address and allow only the proxy through the firewall. Avoid `0.0.0.0` unless access from every host interface is intentional. Docker Engine versions older than 28.0.0 have a documented same-layer-2 caveat for localhost-published ports; see [SECURITY.md](SECURITY.md).

The app reports when the conversion worker is unavailable; jobs waiting in the queue are kept on this server and start when it returns. Check the worker's Compose health with `docker compose ps worker`, or query `http://127.0.0.1:8080/api/worker-status`. The web `/healthz` endpoint checks web/database liveness separately.

## Limits and privacy

- Defaults: 100 MB per file, 500 MB per request, 10 files per job, and 24-hour retention. Change settings in `.env`.
- When `ALLOW_URL_CAPTURE=1` and the URL-access network overlay is active, the web service can fetch bounded public HTTP(S) resources; JavaScript and login pages are unsupported. The worker processes files offline.
- PDF signing includes visual marks and PKCS#12 certificate-backed digital signatures. The checker reports cryptographic integrity, detectable changes, and local certification-policy analysis, which can differ between validators. It does not evaluate certificate trust, revocation, or trusted time. Visual marks are appearances only. Review redactions and generated summaries before sharing.
- No accounts, third-party analytics, or telemetry are built in. Keep the app on a trusted network or behind an authenticated proxy.

Use `docker compose ps`, `docker compose logs -f web worker`, and `docker compose down` to inspect, troubleshoot, and stop the services without deleting its files. Gateway access and error logs are disabled to avoid retaining job links. Use `docker compose ps gateway` to check its health, and inspect web and worker logs for application errors.

<details>
<summary>Configuration defaults</summary>

Leave `ALLOWED_OPERATIONS` empty for all installed tools. Set `ALLOWED_OPERATIONS=image.resize,pdf.merge` to offer only those two tools.

| Setting | Default |
| --- | --- |
| `APP_BIND_ADDRESS` | `127.0.0.1` |
| `APP_PORT` | `8080` |
| `IMAGE_TAG` | `1.9.1` |
| `ALLOWED_OPERATIONS` | |
| `ALLOW_URL_CAPTURE` | `0` |
| `MAX_FILE_SIZE_MB` | `100` |
| `MAX_TOTAL_UPLOAD_MB` | `500` |
| `MAX_FILES_PER_JOB` | `10` |
| `JOB_RETENTION_HOURS` | `24` |
| `WORKER_POLL_SECONDS` | `1` |
| `PUID` | `1000` |
| `PGID` | `1000` |

These are the Compose fallback values from [`.env.example`](.env.example).
The quick start uses [`.env.essentials`](.env.essentials) instead. Edit your existing `.env` in place.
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
