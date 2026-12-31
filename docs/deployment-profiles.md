# Build and deploy image profiles

Image profiles let an operator choose which product capabilities and their
dependencies are installed in an application image. The capability manifest
defines the operations, Python groups, native packages, models, and assets for
each pack. The resolver closes dependencies from that manifest; it does not
guess a pack from a tool's label in the interface.

The web service and conversion worker must use the same image profile and tag.
Compose reads one `IMAGE_TAG` value for both services. Each image is built with
its own packaged capability manifest, so the catalog and API accept only the
operations included in that image.

## Start with Essentials

For a new installation, copy [`.env.essentials`](../.env.essentials) to `.env`.
If it says `local-essentials`, follow the local build below. Release bundles
starting with 1.9.0 pin `<version>-essentials`. After verifying the
release in both registries, run `docker compose up -d`. Both services use
the same image. The Windows launcher prepares this file on a fresh install
and preserves an existing `.env`. If only the SQLite database exists, it
keeps the full compatibility profile.

The release tags are `<version>-essentials`, `<major>.<minor>-essentials`
and `essentials`. Keep the version pinned for repeatable installations.
The `full` and `pdf` profiles can fetch public URLs only when `ALLOW_URL_CAPTURE=1` is explicitly set in `.env` and web is attached to the URL-access network overlay. The launchers select the overlay when URL capture is enabled. For direct Compose use, run `docker compose -f compose.yaml -f compose.url-access.yaml up -d --wait`. This grants the web service outbound access to submitted public pages. By default web uses an internal network without a default external route, with a gateway that forwards inbound traffic to web. The gateway and host are separate trust boundaries, and connecting additional services can change what web can reach. The published 1.9.1 ZIP uses the earlier direct web network. Essentials
and `images` do not offer this operation. Only Essentials omits trained
models among the four standard profiles.

## Build Essentials locally

For conversions without AI models, build from this checkout with Docker
using Linux containers. The build downloads dependencies. No registry tag
for Essentials is required. From a fresh checkout run

```sh
docker build --build-arg PROFILE=essentials -t ghcr.io/paladini/i-love-open-converter:local-essentials .
```

Set `IMAGE_TAG=local-essentials` in `.env`, then run
`docker compose up -d --pull never` and visit http://127.0.0.1:8080.
Follow the migration instructions below before switching existing installs.
Keep the default loopback binding. This local build and Essentials 1.9.1
offer **JPG to PDF**. The 1.9.0 image does not include it. Add JPG or PNG photos, arrange them in
page order, choose a page size and margins, then download one PDF. Admins can
enable this tool alone with `ALLOWED_OPERATIONS=image.to_pdf` on both services.
Essentials omits the scanner, HTML and URL capture,
background removal, form suggestions and filling, OCR, summaries and translation.
It does not impose a firewall on the web service.

For compatibility, explicitly selecting `pdf-core` in a **custom** build still
selects `pdf-forms` and installs OCR. Select `pdf-forms` directly in a custom build for manual form editing without OCR suggestions or OCR dependencies. Essentials selects the core tools alone.

## Choose a profile

| Profile | What it includes | Models and language data |
| --- | --- | --- |
| `essentials` | Everyday image and PDF tasks, including compression, merge and split. | No models or OCR language data. |
| `full` | Every currently implemented image, PDF, Office, and HTML operation. This is the compatibility profile and remains the target for `latest`. | Background removal, PDF summaries, English↔Brazilian Portuguese translation, and the OCR language data required by the included tools. |
| `images` | The complete image tool set, including image-to-PDF scanning. SVG conversion includes its HTML-rendering dependencies; it does not add the separate HTML-to-PDF or HTML-to-image operations. | The U-2-Net model used by background removal. |
| `pdf` | PDF and document workflows, including image-to-PDF scanning, Office-to-PDF, and HTML rendering. It includes the dependencies for OCR, summaries, translation, PDF/A, and certificate-backed signatures. | English and Portuguese OCR data, the FLAN-T5 summary model, and both Argos translation models. |
| `custom` | Operations assigned to the explicitly selected capability packs, plus the packs required by their dependency closure. | Only model and language data required by the selected packs and their dependencies. |

`essentials`, `full`, `images`, and `pdf` are canonical profiles. The `custom` profile is a
build-time composition; it does not create a separate service or queue. A
dependency pack is installed when required, but that dependency does not
automatically expose its own operations. For example, selecting
`pdf-office-export` includes `document-runtime` and `pdf-core` as dependencies while enabling PDF-to-Word, PDF-to-PowerPoint, and PDF-to-Excel. `pdf-markdown` and `pdf-office-export` do not install OCR by default. To keep OCR-assisted export after rebuilding, explicitly select `pdf-ocr` as well. Finish queued OCR jobs and keep their inputs before upgrading. This office pack still includes OpenCV and its bundled classifier assets.

Operations omitted from a profile are omitted from its catalog and are not
accepted by its API. A runtime environment variable cannot add a missing
operation or remove packages from an image. Choose a different image profile
when the set of installed capabilities needs to change.

## Limit the tools available to users

Set `ALLOWED_OPERATIONS` in the Compose `.env` file to expose only the tools
you need. For example, keep image resizing and PDF merging:

```dotenv
ALLOWED_OPERATIONS=image.resize,pdf.merge
```

Use the exact, case-sensitive IDs from the
[operation manifest](../src/i_love_open_converter/capabilities.json) for your
release. An unset or empty value allows all operations installed in the
profile. Whitespace around each ID is ignored. Unknown IDs, duplicate IDs,
empty entries and lists that leave no installed operation stop startup.
A known ID missing from this profile stays disabled. The list restricts
operations, including direct submissions, previews and suggested next tools.
It does not remove packages or change options inside an allowed operation.
URL capture is disabled by default. If you enable `ALLOW_URL_CAPTURE=1`, use the URL-access overlay described above when invoking Compose directly.
There is no public settings endpoint.

1. Let pending jobs finish, then run `docker compose stop`.
2. Edit `.env` and run `docker compose up -d --force-recreate`. If URL capture is enabled, include `-f compose.yaml -f compose.url-access.yaml`. Compose passes
   the same setting to both services and starts web first.
3. Check `docker compose ps`, open the catalog and try an allowed tool.
   If effective operation sets differ, the worker stops before claiming jobs.
   Check `docker compose logs worker` and align both images and settings.

When both services agree, a queued job for a newly disabled operation fails
with `operation_unavailable`. The worker attempts to discard its inputs.
Completed results keep their retention window. To roll back, restore the
previous value or clear it, then recreate both services. Failed jobs must be
submitted again.

## Measured image sizes

CI builds and smoke-tests each canonical profile for `linux/amd64` and
`linux/arm64`. The table shows compressed OCI payload size in decimal
megabytes:

| Profile | `linux/amd64` | `linux/arm64` |
| --- | ---: | ---: |
| **essentials** | 108 MB | 107 MB |
| **full** | 1,063 MB | 997 MB |
| **images** | 407 MB | 375 MB |
| **pdf** | 867 MB | 809 MB |

In this 1.9.0 candidate build, Essentials was about 89–90% smaller than Full.

For these builds, the `images` profile is about 62% smaller than `full`, and
`pdf` is about 18–19% smaller. These figures describe the compressed image
payload, not startup time, runtime memory, or actual disk use. See the
[feature profile matrix](architecture/feature-profile-matrix.md) for exact
byte counts and measurement details.

## Use a published image

Use the exact profile tag listed by the project release or container registry.
Set `IMAGE_TAG` in `.env`; Compose passes that same tag to `web` and `worker`.
For example, set the exact tag published for the profile:

```dotenv
IMAGE_TAG=<published-profile-tag>
```

Then pull and start the services:

```sh
docker compose pull
docker compose up -d
docker compose ps
```

The existing version tag remains the `full` compatibility image, and `latest`
continues to identify `full`. Do not infer a profile tag from a version number;
use the exact tags listed for the release. Keep `web` and `worker` on the same
profile tag.

Use an explicit versioned profile tag for repeatable deployments. For example,
if the release is `1.7.0`, set `IMAGE_TAG=1.7.0-images` or
`IMAGE_TAG=1.7.0-pdf`; the unsuffixed `1.7.0` tag selects `full`. The same
profile tags are provided by GHCR and Docker Hub after the release has been
verified in both registries.

A release is complete only after both registries have the verified profile
tags. If the workflow summary says Docker Hub promotion is pending, use a tag
that is already verified in the registry you chose and wait for the remaining
promotion before treating the release as available in both places.

## Change profiles with existing data

The Compose file bind-mounts `./data` into both services. A profile change
selects a different image tag; it does not change that host directory. Before
switching:

1. Let queued jobs finish. The target profile must include every operation
   still in the queue. If the new worker cannot run a queued operation, the
   job fails with `operation_unavailable` and its uploaded inputs are discarded.
   Keep the original files until you have downloaded your results.
2. Stop the services with `docker compose down` and back up `./data`, which
   contains the SQLite job state and stored files.
3. Change `IMAGE_TAG` in `.env`. For a registry image, pull the exact tag with
   `docker compose pull`; for a locally built custom image, skip the pull.
4. Start the services and check their health with `docker compose ps`. Submit
   one job that uses an operation included in the chosen profile.

Keep the same `./data` directory when changing profiles. A change to the
application version is a separate upgrade: check the release notes for any
database requirements before reusing data across versions.

## Build a custom image

Start with the capability pack names in
[`src/i_love_open_converter/capabilities.json`](../src/i_love_open_converter/capabilities.json).
These packs can be selected directly:

```text
html-render
image-background
image-heif
image-manual-privacy
image-psd
image-raster
image-raw
image-svg
image-to-pdf
office-import
pdf-core
pdf-forms
pdf-markdown
pdf-ocr
pdf-office-export
pdf-pdfa
pdf-signatures
pdf-summary
pdf-text-edit
pdf-translation
```

Select `image-manual-privacy` for manual region blur with Pillow. Automatic face
and plate detection and the `image-privacy` pack have been removed. Replace
`image-privacy` with `image-manual-privacy` in custom build settings before
rebuilding. Before upgrading, remove `image.blur_faces` and `image.blur_plates`
from `ALLOWED_OPERATIONS` in `.env` if present, and add `image.blur_regions`
if manual blur is needed. Startup rejects removed IDs instead of silently
changing the administrator policy. If no IDs remain, explicitly list the tools
you want to allow, for example `ALLOWED_OPERATIONS=image.blur_regions`. An empty
value enables every tool installed in the chosen profile. Finish queued jobs and back up inputs, since old
queued automatic detection jobs cannot run after the upgrade. Earlier versioned
images remain available. Review all selected regions before sharing.

`document-runtime` is selected automatically when a chosen pack requires it;
it cannot be selected directly. The resolver adds each selected pack's complete
dependency closure and validates the target architecture and Python dependency
groups against the project configuration. The image build installs the chosen
groups from the frozen `uv.lock`.

First inspect the plan, then build the same selection. This example enables PDF
export to Word, PowerPoint, and Excel; `pdf-core` is a dependency, but its other operations are not enabled. OCR is not included unless explicitly selected.

```sh
uv run python scripts/feature_profiles.py plan \
  --profile custom \
  --packs pdf-office-export \
  --architecture linux/amd64

docker build --platform linux/amd64 \
  --build-arg PROFILE=custom \
  --build-arg FEATURE_PACKS=pdf-office-export \
  -t ghcr.io/paladini/i-love-open-converter:local-pdf-export .
```

To use that locally built image with the supplied Compose file, set
`IMAGE_TAG=local-pdf-export` in `.env`, then run:

```sh
docker compose config
docker compose up -d
```

Check the rendered Compose configuration to confirm both services reference
`ghcr.io/paladini/i-love-open-converter:local-pdf-export`. The local image is
not published by these commands. Do not run `docker compose pull` for a local
custom tag.

For a canonical profile, use `--build-arg PROFILE=images` or
`--build-arg PROFILE=pdf` and omit `FEATURE_PACKS`. To build for ARM64, change
both `--architecture` and `--platform` to `linux/arm64`. Unknown, repeated, or
dependency-only custom pack names are rejected before an image is assembled.

## Configure the running services

Edit your existing `.env`. `IMAGE_TAG` selects the image. The other listed
settings configure runtime behavior:

| Setting | What it controls |
| --- | --- |
| `APP_BIND_ADDRESS`, `APP_PORT` | Host address and port for the web service. The default bind address is loopback. |
| `MAX_FILE_SIZE_MB`, `MAX_TOTAL_UPLOAD_MB`, `MAX_FILES_PER_JOB` | Upload size and file-count limits. |
| `JOB_RETENTION_HOURS` | How long completed jobs and their files are retained. |
| `WORKER_POLL_SECONDS` | How often the worker checks for queued jobs. |
| `PUID`, `PGID` | User and group IDs used by the containers for files in the data volume. |

These settings do not change the packages, native tools, models, or product
assets included in the selected image. Models and other profile assets are
included at image build time; the worker remains network-isolated at runtime.

See the [main README](../README.md) for the complete tool and format list,
storage behavior, privacy guidance, and troubleshooting commands.
