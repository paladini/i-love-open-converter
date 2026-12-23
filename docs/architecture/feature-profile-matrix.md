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

Canonical profiles select operation packs by manifest `product`, with the
shared image-to-PDF workflow included in both product profiles. The resolver
then adds the transitive closure of every selected pack's `requires` entries.
The core web, API, queue, and worker runtime is common to all profiles.

| Profile | Packs selected directly | Packs added by dependency closure |
| --- | --- | --- |
| `full` | All packs in the manifest, including the shared `document-runtime` pack. | None; all dependencies are already selected. |
| `images` | All packs with `product: images`, including `image-to-pdf`. | `document-runtime` and `html-render`; SVG needs the HTML rendering runtime, but the HTML operations are not enabled by that dependency alone. |
| `pdf` | All packs with `product: pdf`, plus `image-to-pdf` for the cross-product scan workflow. | `document-runtime`. Other required PDF packs, including `pdf-core` and `pdf-ocr`, are selected as PDF product packs. |
| `custom` | The explicitly named operation packs. | The transitive dependency closure from `requires`; dependency packs do not expose their own operations unless explicitly selected. |

`document-runtime` is a shared, dependency-only pack. The custom resolver
rejects it as a direct selection, but includes it whenever a selected operation
pack requires it. A custom image's enabled operation set comes only from the
explicitly selected packs. For example, selecting `pdf-office-export` closes
over `document-runtime`, `pdf-core`, and `pdf-ocr`, while enabling only
`pdf.to_word`, `pdf.to_powerpoint`, and `pdf.to_excel`.

The following direct selections and dependencies reflect manifest schema v2.
The full operation IDs remain in the manifest so docs and tests do not maintain
a second capability contract.

| Pack ID | Product | Operation boundary | Manifest dependencies | Main runtime contents |
| --- | --- | --- | --- | --- |
| `image-raster` | images | Raster convert, JPG convert, resize, compress, rotate, meme, upscale, crop, watermark, and editor. | — | Pillow; operation templates and assets resolved from the manifest. |
| `image-privacy` | images | Face, plate, and manually selected region blur. | `document-runtime` | OpenCV headless and its detection data; manual region editing also uses shared browser assets. |
| `image-background` | images | Background removal. | `image-raster` | `rembg[cpu]`, ONNX Runtime, and `u2netp.onnx`. |
| `image-heif` | images | HEIC/HEIF/HIF conversion. | `image-raster` | Custom libheif build, libde265, libjpeg-turbo, `heif-info`, and `heif-dec`. |
| `image-raw` | images | Camera RAW conversion. | `image-raster` | rawpy and LibRaw; OpenMP, LittleCMS, and GPL demosaic packs are disabled. |
| `image-psd` | images | PSD conversion. | `image-raster` | `psd-tools[composite]` and `olefile`. |
| `image-svg` | images | Static SVG conversion. | `document-runtime`, `html-render` | SVG validation and the shared isolated HTML renderer with its native libraries and fonts. This dependency does not enable HTML-to-PDF or HTML-to-image operations in `images`. |
| `image-to-pdf` | images | Image scan, crop, and page-layout workflows that produce PDF. | `document-runtime` | Shared document runtime and operation-specific browser assets. Selected by both canonical product profiles. |
| `pdf-core` | pdf | Merge, split, rotate, compress, render, extract images, watermark, page numbers, organize, crop, edit, visual sign, protect, unlock, redact, forms, repair, and compare. | `document-runtime`, `pdf-ocr` | pypdf plus shared PyMuPDF, Pillow, and NumPy. `pdf.sign` is a visual signature. |
| `pdf-markdown` | pdf | Export PDF text, tables, headings, and embedded images to Markdown. | `document-runtime`, `pdf-ocr` | pymupdf4llm and pypdf plus shared PyMuPDF, Pillow, and NumPy. The optional OCR setting uses the `pdf-ocr` dependency. |
| `pdf-office-export` | pdf | PDF to Word, PowerPoint, and Excel. | `document-runtime`, `pdf-core`, `pdf-ocr` | pdf2docx, python-pptx, and xlsxwriter. OCR remains an optional path for supported scanned inputs. |
| `office-import` | pdf | Word, PowerPoint, and Excel to PDF. | `document-runtime` | `olefile` validates legacy `.doc`, `.ppt`, and `.xls` inputs; LibreOffice Writer, Calc, and Impress plus headless Java perform conversion. |
| `html-render` | pdf | HTML file or bounded public URL to PDF or images. | `document-runtime` | WeasyPrint, lxml, Pango, HarfBuzz subset support, and fonts. The web process handles bounded URL fetches; the worker has no network. |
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
| `image-privacy` | `image.blur_faces`, `image.blur_plates`, `image.blur_regions` |
| `image-background` | `image.remove_background` |
| `image-heif` | `image.from_heic` |
| `image-raw` | `image.from_raw` |
| `image-psd` | `image.from_psd` |
| `image-svg` | `image.from_svg` |
| `pdf-core` | `pdf.merge`, `pdf.split`, `pdf.rotate`, `pdf.compress`, `pdf.to_image`, `pdf.extract_images`, `pdf.watermark`, `pdf.page_numbers`, `pdf.organize`, `pdf.crop`, `pdf.edit`, `pdf.sign`, `pdf.protect`, `pdf.unlock`, `pdf.redact`, `pdf.forms`, `pdf.repair`, `pdf.compare` |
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

- The full compatibility image is verified on native `linux/amd64` and
  `linux/arm64` CI runners. The manifest declares both architectures for the
  current packs; that declaration alone does not prove a profile image builds
  or runs on both. Profile-specific native build and smoke evidence belongs to
  #37.
- Compose supplies the same image tag to `web` and `worker`; both mount the
  same data directory and SQLite queue. The worker uses `network_mode: none`
  and bounded memory, PID, and temporary storage. Only the web process handles
  the supported public-URL fetch path.
- The packaged manifest filters catalog/API operations and worker dispatch as
  one contract. A profile image must pass startup and included-operation smoke
  checks before publication.
- File processing and results remain on the operator's configured data volume.
  Profile switching does not alter the bind-mount definition, but operators
  should check pending jobs against the target profile's included operations
  and back up their data before an application-version upgrade.

## Measured full-image CI baseline

The CI container job builds the v1.6.2 full image natively for each
architecture and exports a temporary OCI layout without pushing to a registry.
`scripts/report_oci_image_size.py` records compressed layer, config, and
single-platform manifest descriptor bytes, plus wall time for build and export.
The compressed OCI payload total excludes `index.json`, outer tar framing, and
separate provenance attestation manifests. For gzip or uncompressed layers,
the reporter streams layer content to count uncompressed tar bytes without
extracting files; it marks unpacked size unavailable for formats that the
standard library cannot decode.

| Platform | Compressed OCI payload | Compressed layer blobs | Uncompressed layer tar bytes | Build and export time | Evidence |
| --- | ---: | ---: | ---: | ---: | --- |
| `linux/amd64` | 973,634,978 bytes | 973,614,933 bytes | 2,285,261,312 bytes | 320 seconds | [CI run 51064422238, attempt 2](https://github.com/paladini/i-love-open-converter/actions/runs/51064422238) |
| `linux/arm64` | 908,273,414 bytes | 908,253,375 bytes | 2,143,170,560 bytes | 179 seconds | [CI run 51064422238, attempt 1](https://github.com/paladini/i-love-open-converter/actions/runs/51064422238) |

The successful native reports are retained as 30-day workflow artifacts and
appear in the CI job summaries. The AMD64 build passed on its second attempt
after a transient upstream HTTP 429. Do not use the outer OCI tar file size as
the registry image size.

This table measures only the full v1.6.2 image. It does not establish profile
size, image transfer savings, startup time, or memory use. Add per-profile,
per-architecture measurements after the profile CI in #37 completes; until
then, do not set profile size budgets or state size/performance improvements.

## Related architecture decision

See [ADR 0001: Keep the profile boundary inside one application image](adr/0001-image-profile-boundaries.md).
