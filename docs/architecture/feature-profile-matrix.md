# Feature packs, profile resolution, and image baseline

The capability manifest at
[`src/i_love_open_converter/capabilities.json`](../../src/i_love_open_converter/capabilities.json)
is the source of truth for operation-to-pack assignment, pack dependencies,
Python groups, native packages, models, assets, and declared architectures.
`scripts/feature_profiles.py` resolves canonical and custom selections from
that manifest. The manifest is packaged into each image and is read by the web
application and worker.

The measured image baseline below belongs to the published full compatibility
image at v1.6.2 (`main`, `e07948c0c329d10619bce82772e25c93108010a7`). It is
evidence for [issue #34](https://github.com/paladini/i-love-open-converter/issues/34)
and the profile initiative in
[#33](https://github.com/paladini/i-love-open-converter/issues/33); it is not a
measurement of the `images`, `pdf`, or `custom` profiles.

## Profile selection and dependency closure

The `images` and `pdf` profiles select packs by manifest `product`, with the
shared image-to-PDF workflow included in both. Essentials selects a fixed
subset and `full` selects all packs. The resolver
then adds the transitive closure of every selected pack's `requires` entries.
The core web, API, queue, and worker runtime is common to all profiles.

| Profile | Packs selected directly | Packs added by dependency closure |
| --- | --- | --- |
| `full` | All packs in the manifest, including the shared `document-runtime` pack. | None; all dependencies are already selected. |
| `images` | All packs with `product: images`, including `image-to-pdf`. | `document-runtime` and `html-render`; SVG needs the HTML rendering runtime, but the HTML operations are not enabled by that dependency alone. |
| `essentials` | Explicit selection of `image-raster`, `image-manual-privacy`, and `pdf-core`. | `document-runtime` only. |
| `pdf` | All packs with `product: pdf`, plus `image-to-pdf` for the cross-product scan workflow. | `document-runtime`. Other required PDF packs, including `pdf-core` and `pdf-ocr`, are selected as PDF product packs. |
| `custom` | The explicitly named operation packs. | The transitive dependency closure from `requires`; dependency packs do not expose their own operations unless explicitly selected. |

`document-runtime` is a shared, dependency-only pack. The custom resolver
rejects it as a direct selection, but includes it whenever a selected operation
pack requires it. A custom image's enabled operation set comes from its selected packs, with compatibility exceptions for `image-privacy` and `pdf-core`. Selecting `image-privacy` also selects `image-manual-privacy` to retain manual blur for existing configurations. For example, selecting `pdf-office-export` closes
over `document-runtime`, `pdf-core`, and `pdf-ocr`, while enabling only
`pdf.to_word`, `pdf.to_powerpoint`, and `pdf.to_excel`.

The following direct selections and dependencies reflect manifest schema v2.
The full operation IDs remain in the manifest so docs and tests do not maintain
a second capability contract.

| Pack ID | Product | Operation boundary | Manifest dependencies | Main runtime contents |
| --- | --- | --- | --- | --- |
| `image-raster` | images | Raster convert, JPG convert, resize, compress, rotate, meme, upscale, crop, watermark, and editor. | — | Pillow; operation templates and assets resolved from the manifest. |
| `image-privacy` | images | Automatic face and plate blur. | `document-runtime` | OpenCV headless and its detection data. |
| `image-manual-privacy` | images | Manually selected region blur. | `image-raster` | Pillow and the shared region editor, with no classifier. |
| `image-background` | images | Background removal. | `image-raster` | `rembg[cpu]`, ONNX Runtime, and `u2netp.onnx`. |
| `image-heif` | images | HEIC/HEIF/HIF conversion. | `image-raster` | Custom libheif build, libde265, libjpeg-turbo, `heif-info`, and `heif-dec`. |
| `image-raw` | images | Camera RAW conversion. | `image-raster` | rawpy and LibRaw; OpenMP, LittleCMS, and GPL demosaic packs are disabled. |
| `image-psd` | images | PSD conversion. | `image-raster` | `psd-tools[composite]` and `olefile`. |
| `image-svg` | images | Static SVG conversion. | `document-runtime`, `html-render` | SVG validation and the shared isolated HTML renderer with its native libraries and fonts. This dependency does not enable HTML-to-PDF or HTML-to-image operations in `images`. |
| `image-to-pdf` | images | Image scan, crop, and page-layout workflows that produce PDF. | `document-runtime` | OpenCV headless for corner detection, perspective and cleanup, plus the shared document runtime and browser assets. Selected by both canonical product profiles. |
| `pdf-forms` | pdf | Fill forms and suggest fields. | `pdf-core`, `pdf-ocr` | OCR supports suggestions on scanned pages. |
| `pdf-core` | pdf | Merge, split, rotate, compress, render, extract images, watermark, page numbers, organize, crop, edit, visual sign, protect, unlock, redact, repair, and compare. | `document-runtime` | pypdf plus shared PyMuPDF, Pillow, and NumPy. `pdf.sign` is a visual signature. |
| `pdf-markdown` | pdf | Export PDF text, tables, headings, and embedded images to Markdown. | `document-runtime`, `pdf-ocr` | pymupdf4llm and pypdf plus shared PyMuPDF, Pillow, and NumPy. The optional OCR setting uses the `pdf-ocr` dependency. |
| `pdf-office-export` | pdf | PDF to Word, PowerPoint, and Excel. | `document-runtime`, `pdf-core`, `pdf-ocr` | pdf2docx, python-pptx, and xlsxwriter. OCR remains an optional path for supported scanned inputs. |
| `office-import` | pdf | Word, PowerPoint, and Excel to PDF. | `document-runtime` | `olefile` validates legacy `.doc`, `.ppt`, and `.xls` inputs; LibreOffice Writer, Calc, and Impress plus headless Java perform conversion. |
| `html-render` | pdf | HTML file or bounded public URL to PDF or images. | `document-runtime` | WeasyPrint, lxml, Pango, HarfBuzz subset support, and fonts. The web process handles bounded URL fetches only when `ALLOW_URL_CAPTURE=1`; the worker has no network. |
| `pdf-ocr` | pdf | Searchable PDF OCR and optional OCR paths in PDF export, Markdown, summary, and translation workflows. | `document-runtime` | OCRmyPDF, Ghostscript, Tesseract, and English/Portuguese trained data. |
| `pdf-pdfa` | pdf | PDF to PDF/A conversion with output validation. | `document-runtime` | Ghostscript, sRGB ICC profile, Java, and veraPDF. |
| `pdf-summary` | pdf | Local PDF summaries. | `document-runtime`, `pdf-ocr` | PyMuPDF extractive fallback plus optional CTranslate2, SentencePiece, and FLAN-T5-small INT8 model. |
| `pdf-translation` | pdf | Local English↔Brazilian Portuguese translation. | `document-runtime`, `pdf-ocr` | CTranslate2, SentencePiece, and the two pinned Argos/OPUS models. Model archives are hash-verified at build time. |
| `pdf-signatures` | pdf | Certificate-backed signing and signature verification. | `document-runtime` | pyHanko, cryptography, and certificate validation dependencies. Trust, revocation, and trusted time are outside the verification claim. |
| `pdf-text-edit` | pdf | Edit selectable PDF text. | `document-runtime` | Shared document runtime; no separate third-party package group. |
| `document-runtime` | shared | Dependency-only; no operations are assigned directly to this pack. | — | PyMuPDF, Pillow, and NumPy. Included as a dependency where required. |

## Operation IDs by pack

The operation identifiers are listed here so changes to the product catalog can
be checked against pack ownership. `document-runtime` is dependency-only and
does not directly enable operations.

| Pack | Operation IDs |
| --- | --- |
| `image-raster` | `image.convert`, `image.from_jpg`, `image.resize`, `image.compress`, `image.rotate`, `image.meme`, `image.upscale`, `image.editor`, `image.crop`, `image.watermark` |
| `image-privacy` | `image.blur_faces`, `image.blur_plates` |
| `image-manual-privacy` | `image.blur_regions` |
| `image-background` | `image.remove_background` |
| `image-heif` | `image.from_heic` |
| `image-raw` | `image.from_raw` |
| `image-psd` | `image.from_psd` |
| `image-svg` | `image.from_svg` |
| `pdf-core` | `pdf.merge`, `pdf.split`, `pdf.rotate`, `pdf.compress`, `pdf.to_image`, `pdf.extract_images`, `pdf.watermark`, `pdf.page_numbers`, `pdf.organize`, `pdf.crop`, `pdf.edit`, `pdf.sign`, `pdf.protect`, `pdf.unlock`, `pdf.redact`, `pdf.repair`, `pdf.compare` |
| `pdf-forms` | `pdf.forms` |
| `pdf-markdown` | `pdf.to_markdown` |
| `pdf-office-export` | `pdf.to_word`, `pdf.to_powerpoint`, `pdf.to_excel` |
| `office-import` | `office.word_to_pdf`, `office.powerpoint_to_pdf`, `office.excel_to_pdf` |
| `html-render` | `html.to_pdf`, `html.to_image` |
| `pdf-ocr` | `pdf.ocr` |
| `pdf-pdfa` | `pdf.pdfa` |
| `pdf-summary` | `pdf.summary` |
| `pdf-translation` | `pdf.translate` |
| `pdf-signatures` | `pdf.sign_certificate`, `pdf.verify_signature` |
| `pdf-text-edit` | `pdf.edit_text` |
| `document-runtime` | — |
| `image-to-pdf` | `image.to_pdf` |

In Essentials builds after 1.9.0, the profile resolver assigns `image.to_pdf`
to `image-raster` and uses the document runtime already included by `pdf-core`.
Only the main page is needed. The scanner module, page, JS and preview route
stay unavailable. The HTTP boundary and worker both reject `scan_pages` in
that profile. The custom `image-to-pdf` pack still includes the scanner.

`image-raster`, OpenCV, rendering, and PDF dependencies overlap. Do not infer
that installing a dependency pack enables its product operations. In
particular, `html-render` is a direct PDF product pack and a dependency of
`image-svg`; `image-to-pdf` is selected in both `images` and `pdf`; and OCR is
an optional workflow inside several PDF operation packs.

## Manifest, dependencies, models, and assets

Core project dependencies are declared in `pyproject.toml`; optional Python
groups correspond to capability packs and resolve through `uv.lock`. Image
builds select only the groups in the resolved profile and install them from the
frozen lockfile. The profile selection also filters apt packages, native
artifacts, models, templates, and static assets. Templates and static files
referenced by active operations are retained with the shared shell assets; the
others are removed from the prepared build context.

Model and native artifacts are included only when required by a selected pack
or its dependency closure. Background removal uses the U-2-NetP model; PDF
summary and translation use their pinned local models; OCR uses its English and
Portuguese trained data. These resources are installed at image build time.
The worker remains network-isolated and does not download packages or models
at service startup.

The common application runtime includes FastAPI, Uvicorn, Jinja2, multipart
handling, SQLite-backed job state, shared input/output storage, and the worker.
`capabilities.py` validates the packaged manifest. The web catalog, route
availability, and API acceptance derive from implemented operations in that
manifest; worker dispatch uses the same operation contract. Operations omitted
from a profile have no active template or operation-specific assets and are
rejected by the API as unsupported.

Third-party source and bundled notices for models, OpenCV cascades, HEIF,
LibRaw/rawpy, OCR data, translation models, FLAN-T5, and Cropper.js are recorded
in `THIRD_PARTY_NOTICES.md` and `licenses/`. Profile builds must retain notices
for the included dependencies and data. This inventory does not imply that a
transitive package can be removed independently of its tested pack boundary.

## Runtime and architecture constraints

- `essentials`, `full`, `images`, and `pdf` are the canonical profiles. Their published
  versioned profile tags are intended to resolve to multi-platform images for
  `linux/amd64` and `linux/arm64`. CI must build and smoke each profile on a
  native runner for each architecture before the registry tag is promoted.
  The manifest's architecture declarations are inputs to resolution; they are
  not build evidence by themselves.
- `custom` is a build-time composition for operators who need another set of
  operation packs. Its available architectures follow the selected packs'
  manifest declarations and the actual build environment. It is not one of the
  public canonical release profiles and does not have a shared public tag.
- Compose supplies the same image tag to `web` and `worker`; both mount the
  same data directory and SQLite queue. The worker uses `network_mode: none`
  and bounded memory, PID, and temporary storage. Only the web process handles
  the supported public-URL fetch path, which is disabled unless explicitly enabled with `ALLOW_URL_CAPTURE=1`.
- The packaged manifest filters catalog/API operations and worker dispatch as
  one contract. An operation omitted from the chosen image is absent from the
  catalog and rejected by the API. Selecting a dependency pack does not expose
  that pack's own operations unless the operation pack was selected directly.
- File processing and results remain on the operator's configured data volume.
  Profile switching does not alter the bind-mount definition, but operators
  should check pending jobs against the target profile's included operations
  and back up their data before an application-version upgrade.

`PROFILE` and, for `custom`, `FEATURE_PACKS` are Docker build arguments. They
determine Python dependency groups, native packages, models, templates, and
assets included in the image. They do not change an already built image at
runtime. In Compose, `IMAGE_TAG` selects one image for both services; `.env`
settings such as upload limits, port, retention, and user IDs configure the
running services but cannot add a missing operation or remove installed image
contents. See the [English deployment guide](../deployment-profiles.md) and
[Português (Brasil) deployment guide](../deployment-profiles.pt-BR.md) for
operator commands, custom build examples, and profile migration steps.

## Registry tags and compatibility

Container tags omit the Git tag's leading `v`. The version and moving tags
without a profile suffix continue to mean the `full` compatibility image, so
existing Compose installations keep the complete feature set. Profile tags
identify the canonical profile explicitly:

| Profile | Version tag | Minor tag | Moving profile tag | Compatibility behavior |
| --- | --- | --- | --- | --- |
| `full` | `<version>` and `<version>-full` | `<major>.<minor>` and `<major>.<minor>-full` | `latest` and `full` | Existing bare version/minor tags and `latest` remain `full`. |
| `essentials` | `<version>-essentials` | `<major>.<minor>-essentials` | `essentials` | Planned from 1.9.0. Use only after registry verification. |
| `images` | `<version>-images` | `<major>.<minor>-images` | `images` | Contains the canonical image workflow operations and their dependencies. |
| `pdf` | `<version>-pdf` | `<major>.<minor>-pdf` | `pdf` | Contains the canonical PDF/document workflow operations and their dependencies. |

The tag set is complete only after publication to GHCR and Docker Hub.
Release automation first builds every canonical profile on both architectures
under temporary staging tags. It promotes stable tags only after all eight builds
succeed, then checks that every final tag has exactly one `linux/amd64` and one
`linux/arm64` image manifest. Moving aliases must also match their versioned
profile tag by architecture digest. The unsuffixed `<version>`,
`<major>.<minor>`, and `latest` tags are assembled only from the `full` images;
they must never point at `essentials`, `images` or `pdf`.

The release workflow publishes to Docker Hub automatically when both
`DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN` repository secrets are configured.
If they are absent, its summary explicitly leaves Docker Hub promotion pending;
the release is complete only after an operator runs
`./scripts/publish-container.ps1 -Version <version>` and verifies the matching
profile tags in both registries. Operators should use an explicit, versioned
profile tag in `.env` for repeatable deployments, for example
`IMAGE_TAG=<version>-images`; use `images` or `pdf` only when intentionally
following that profile's moving release.

Keep `web` and `worker` on the same profile tag. To change profiles, finish or
review queued jobs, stop the services, back up `./data`, change `IMAGE_TAG`,
pull the exact tag, and start both services again. The Compose volume and job
database stay in place, but pending jobs may name operations that the target
profile does not contain. An application version upgrade is separate from a
profile change; check its release notes for data migrations. The deployment
guides provide the full procedure.

## CI image-size measurements

### Version 1.9.0 candidate

The README and deployment guides use these compressed OCI payloads from
[CI run 51728415035](https://github.com/paladini/i-love-open-converter/actions/runs/51728415035)
at `1dade2d`. Each figure sums the compressed layers, configuration and
platform manifest. Published tags can differ after subsequent changes.

| Profile | linux/amd64 bytes | linux/arm64 bytes |
| --- | ---: | ---: |
| `essentials` | 108,156,960 | 107,099,094 |
| `full` | 1,062,500,509 | 996,875,718 |
| `images` | 407,393,076 | 375,373,317 |
| `pdf` | 867,002,079 | 808,744,104 |

### Historical comparison

The previous published full image at v1.6.2 (`main`,
`e07948c0c329d10619bce82772e25c93108010a7`) is the versioned comparison
baseline. Its historical native CI measurements are:

| Platform | Compressed OCI payload | Compressed layer blobs | Unpacked layer bytes | Build and export time | Evidence |
| --- | ---: | ---: | ---: | ---: | --- |
| `linux/amd64` | 973,634,978 bytes | 973,614,933 bytes | 2,285,261,312 bytes | 320 seconds | [CI run 51064422238, attempt 2](https://github.com/paladini/i-love-open-converter/actions/runs/51064422238) |
| `linux/arm64` | 908,273,414 bytes | 908,253,375 bytes | 2,143,170,560 bytes | 179 seconds | [CI run 51064422238, attempt 1](https://github.com/paladini/i-love-open-converter/actions/runs/51064422238) |

CI builds and smoke-tests every canonical profile on native runners for each
supported architecture. Each JSON report is retained as a profile-and-platform
named workflow artifact and appears in its job summary. The six rows below
record the successful builds from [CI run 51218866641](https://github.com/paladini/i-love-open-converter/actions/runs/51218866641).
The report values exclude the outer OCI tar file; they are not estimated from
build logs.

BuildKit cache is stored in a separate scope for each profile and architecture,
so a warm `images/amd64` build cannot overwrite the `pdf/arm64` cache. Docker's
build summary and downloadable build record show cache utilization for each
job; the reported duration is the observed build and OCI export time and can be
compared across repeat runs with the same profile, architecture, and runner.

| Profile | Platform | Compressed OCI payload | Compressed layer blobs | Unpacked layer bytes | Delta from v1.6.2 full | Build and export time | Evidence |
| --- | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `full` | `linux/amd64` | 1,061,571,341 bytes | 1,061,552,065 bytes | 2,466,629,632 bytes | +87,936,363 bytes (+9.03%) | 51 seconds | [CI run 51218866641](https://github.com/paladini/i-love-open-converter/actions/runs/51218866641) |
| `full` | `linux/arm64` | 996,001,223 bytes | 995,981,943 bytes | 2,323,899,904 bytes | +87,727,809 bytes (+9.66%) | 34 seconds | [CI run 51218866641](https://github.com/paladini/i-love-open-converter/actions/runs/51218866641) |
| `images` | `linux/amd64` | 406,969,361 bytes | 406,950,097 bytes | 1,141,231,616 bytes | Not applicable | 398 seconds | [CI run 51218866641](https://github.com/paladini/i-love-open-converter/actions/runs/51218866641) |
| `images` | `linux/arm64` | 374,952,946 bytes | 374,933,686 bytes | 1,078,895,104 bytes | Not applicable | 368 seconds | [CI run 51218866641](https://github.com/paladini/i-love-open-converter/actions/runs/51218866641) |
| `pdf` | `linux/amd64` | 866,111,680 bytes | 866,092,419 bytes | 1,902,799,872 bytes | Not applicable | 415 seconds | [CI run 51218866641](https://github.com/paladini/i-love-open-converter/actions/runs/51218866641) |
| `pdf` | `linux/arm64` | 807,858,136 bytes | 807,838,880 bytes | 1,775,553,024 bytes | Not applicable | 319 seconds | [CI run 51218866641](https://github.com/paladini/i-love-open-converter/actions/runs/51218866641) |

The CI JSON records `profile`, `platform`, `architecture`, compressed layer,
config, manifest and compressed OCI payload bytes, the v1.6.2 baseline and
delta where applicable, unpacked layer bytes, and build/export duration. The
reporter's compressed OCI payload is the sum of the selected platform's layer,
config, and manifest descriptor sizes. It excludes the multi-platform index,
`index.json`, outer tar framing, and separate provenance attestation
manifests. Unpacked layer bytes are the sum of uncompressed layer tar stream
bytes after decoding supported gzip layers; they do not represent extracted
root filesystem size, deduplicated storage, or on-disk usage. The duration
covers the native image build and OCI export and can vary with runner and
network conditions.

The `images` payload is about 62% smaller than `full` on both architectures;
the `pdf` payload is about 18–19% smaller. The `full` profile is 9.03% larger
than the v1.6.2 baseline on `linux/amd64` and 9.66% larger on `linux/arm64`;
profile selection reduces the contents operators need to pull when they do
not need every product family. These measurements describe image artifacts
only. They do not establish startup speed, memory use, runtime performance,
or end-user transfer time. Build durations vary with cache, runner, and
network conditions and are not performance guarantees.

## Related architecture decision

See [ADR 0001: Keep the profile boundary inside one application image](adr/0001-image-profile-boundaries.md).
