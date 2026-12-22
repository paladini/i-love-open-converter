# Feature profile inventory and image baseline

This inventory describes the full compatibility image at v1.6.2 (`main`,
`e07948c0c329d10619bce82772e25c93108010a7`). It is the evidence baseline for
[issue #34](https://github.com/paladini/i-love-open-converter/issues/34) and
the profile initiative in
[issue #33](https://github.com/paladini/i-love-open-converter/issues/33).
Candidate packs remain analysis labels for image contents; the application
still builds and publishes the full compatibility image. A versioned capability
manifest now describes the operations and their runtime requirements and is
shared by the web app and worker. Profile-specific package and asset selection
is the follow-up in #36.

The operation list comes from `SUPPORTED_OPERATIONS` in `main.py` plus
`FAMILIES` in `office_ops.py`. The checked-in `OPERATION_CASES` map in
`tests/test_conversion_coverage.py` supplies the success witness for each of
the 53 accepted operations. `PDF_TOOL_ROUTES`, the catalog in `templates/`,
and the bilingual README format tables cross-check the UI and documented
surfaces.

## Candidate capability packs

| Candidate pack | Current operation IDs | Current dependency and asset evidence |
| --- | --- | --- |
| `image-raster` | `image.convert`, `image.from_jpg`, `image.resize`, `image.compress`, `image.rotate`, `image.meme`, `image.upscale`, `image.crop`, `image.watermark`, `image.editor` | Pillow. Image editor and tool controls also need the related template and JavaScript/CSS assets. |
| `image-privacy` | `image.blur_faces`, `image.blur_plates`, `image.blur_regions` | Pillow for image edits; OpenCV headless and its bundled Haar cascades for automated face and plate detection. Manual region selection does not require OpenCV. See `image_ops.py` and `THIRD_PARTY_NOTICES.md` (OpenCV package license: Apache-2.0). |
| `image-background` | `image.remove_background` | `rembg[cpu]`, ONNX Runtime, and the bundled `u2netp.onnx` weights. The model is downloaded and SHA-256 checked during image build; the U-2-Net notice is Apache-2.0. |
| `image-heif` | `image.from_heic` | Custom libheif 1.23.7 build, libde265, libjpeg-turbo, and `heif-info` / `heif-dec`. The current build disables unrelated libheif codecs. Notices record LGPL/MIT obligations and source URLs. |
| `image-raw` | `image.from_raw` | rawpy 0.28.0 custom wheel and LibRaw 0.22.3 shared library. OpenMP, LittleCMS, and GPL demosaic packs are disabled; MIT and dual LGPL-2.1/CDDL notices are bundled. |
| `image-psd` | `image.from_psd` | `psd-tools[composite]` and `olefile`, plus Pillow for raster output. The psd-tools notice is MIT. |
| `image-svg` | `image.from_svg` | Static SVG validation uses the Python standard library. Rasterization reuses the isolated `html_worker` and therefore also needs the HTML renderer and its native libraries. |
| `pdf-core` | `image.to_pdf`, `pdf.merge`, `pdf.split`, `pdf.rotate`, `pdf.compress`, `pdf.to_image`, `pdf.extract_images`, `pdf.to_markdown`, `pdf.watermark`, `pdf.page_numbers`, `pdf.organize`, `pdf.crop`, `pdf.edit`, `pdf.edit_text`, `pdf.sign`, `pdf.protect`, `pdf.unlock`, `pdf.redact`, `pdf.forms`, `pdf.repair`, `pdf.compare` | PyMuPDF, pypdf, Pillow, common file/queue runtime, and route-specific templates/assets. `image.to_pdf` also contains scan-page behavior that imports NumPy. NumPy is currently transitive in the lock, despite direct use in `scan_ops.py` and image privacy code. `pdf.sign` is a visual signature. |
| `pdf-office-export` | `pdf.to_word`, `pdf.to_powerpoint`, `pdf.to_excel` | PyMuPDF plus `pdf2docx`, `python-pptx`, and `xlsxwriter`; format-specific worker modules and output templates/assets. Some shared transitive dependencies must be tested before a pack boundary is fixed. |
| `office-import` | `office.word_to_pdf`, `office.powerpoint_to_pdf`, `office.excel_to_pdf` | LibreOffice Writer, Calc, and Impress executables. Conversion runs in a bounded, isolated subprocess. The image currently installs `default-jre-headless` as well. |
| `html-render` | `html.to_pdf`, `html.to_image` | WeasyPrint, Pango, HarfBuzz subset library, and fonts. HTML and SVG rendering use an isolated subprocess. Only the web process fetches bounded public URLs; the worker has no network. |
| `pdf-ocr` | `pdf.ocr`; optional OCR paths for `pdf.to_word`, `pdf.to_excel`, `pdf.to_markdown`, `pdf.summary`, and `pdf.translate` | OCRmyPDF, Ghostscript, Tesseract, and English/Portuguese trained data. Notices identify OCRmyPDF as MPL-2.0 and Tesseract/trained data as Apache-2.0. |
| `pdf-pdfa` | `pdf.pdfa` | Ghostscript, its sRGB ICC profile, veraPDF 1.30.4, and Java. The verifier is installed in a build stage and copied into the final image. |
| `pdf-summary` | `pdf.summary` | PyMuPDF extractive fallback plus optional CTranslate2, SentencePiece, and the pinned FLAN-T5-small INT8 model for abstractive output. The bundled model is Apache-2.0. |
| `pdf-translation` | `pdf.translate` | CTranslate2, SentencePiece, and two pinned Argos/OPUS English↔Brazilian Portuguese model packages. Model archives are hash-verified at build time; notices record CC BY 4.0 model attribution. |
| `pdf-signatures` | `pdf.sign_certificate`, `pdf.verify_signature` | pyHanko, cryptography, and the certificate validation dependency set. Certificate-chain trust, revocation, and trusted time are explicitly outside the product's verification claim. |

The common application and job-queue layer is shared by every candidate
profile: FastAPI, Uvicorn, Jinja2, multipart parsing, SQLite-backed job state,
shared input/output storage, and the worker. The manifest and lazy import
boundary are implemented in #35, so catalog visibility, route registration,
API validation, and worker dispatch use the same operation contract. #36 will
select the matching Python packages, native tools, model files, and static
assets when each image is built.

All 53 current operation IDs are listed above. A dependency can belong to more
than one pack: Pillow and PyMuPDF are used across tools; `html-render` is also
needed by `image-svg`; and OCR is an optional path inside several PDF
operations. Pack boundaries must follow those overlaps rather than the UI's
product labels alone.

## Installed dependency and artifact inventory

The current direct runtime package list is in `pyproject.toml` and its exact
resolution in `uv.lock`. It includes FastAPI, Jinja2, Pillow, python-multipart,
Uvicorn, pypdf, olefile, PyMuPDF, pdf2docx, python-pptx, xlsxwriter,
rembg/ONNX Runtime, OpenCV, OCRmyPDF, WeasyPrint, lxml, CTranslate2,
SentencePiece, psd-tools, rawpy, pyHanko, and cryptography. Transitive wheels
remain part of the image until a lockfile and import test establish a safe
feature boundary. In particular, NumPy is imported by source code but is not a
direct project dependency today.

The final Debian image installs Ghostscript, URW/DejaVu fonts, libde265,
libjpeg-turbo, Pango, HarfBuzz, Java, three LibreOffice components, Tesseract,
and English/Portuguese Tesseract data. Multi-stage builders also produce
libheif/LibRaw artifacts, veraPDF, U2NetP weights, an INT8 summary model, and
offline translation data. Build-only compilers and model conversion toolchains
are not copied as final runtime packages, although their outputs are.

Third-party source and bundled notices for models, OpenCV cascades, HEIF,
LibRaw/rawpy, OCR data, translation models, FLAN-T5, and Cropper.js are
documented in `THIRD_PARTY_NOTICES.md` and `licenses/`. Other Python and Debian
package notices remain with their resolved packages. This table is a
dependency map, not a claim that every transitive package can already be
removed independently.

The application templates and static assets are copied together today. The
operation-specific route/template/JavaScript relationship is visible in
`PDF_TOOL_ROUTES`, `templates/`, and `static/js/`; shared shell files such as
`app.js`, `tool-shell.js`, CSS, fonts, and brand assets may remain common even
when a profile omits a product. Cropper.js is vendored locally and licensed
MIT.

## Runtime and architecture constraints

- The full image is built on native `linux/amd64` and `linux/arm64` CI runners;
  these are the currently verified container architectures. This does not
  independently certify each proposed pack before its own build and smoke
  checks exist.
- Compose uses one exact image tag for the web service and worker. Both mount
  the same data directory and SQLite queue. The worker has `network_mode: none`
  and bounded memory/PIDs/tmp storage; the web service handles the explicitly
  supported public-URL fetch path.
- Offline translation/OCR/model data is installed during image build. No
  profile may download packages or models at service startup.
- File processing and results remain local to the operator's configured data
  volume. The profile proposal must preserve this behavior and the current
  worker isolation contract.

## CI size baseline

The CI `container` job builds the current full image natively for each
architecture and exports a temporary OCI layout without pushing to a registry.
`scripts/report_oci_image_size.py` records the selected platform's compressed
layer, config, and manifest descriptor bytes, plus the wall time for the build
and OCI export. Its compressed payload total is the layer, config, and
single-platform image manifest bytes; it excludes the OCI `index.json` and
outer tar framing. It also excludes separate provenance attestation manifests,
which are attached to the image index and are not part of the selected
platform's runnable layer payload. For gzip or uncompressed layers, the
reporter streams layer content to count uncompressed tar bytes without
extracting files. It marks unpacked size unavailable when a layer format
cannot be decoded by the standard library.

| Platform | Compressed OCI payload | Compressed layer blobs | Uncompressed layer tar bytes | Build and export time | Evidence |
| --- | ---: | ---: | ---: | ---: | --- |
| `linux/amd64` | 0.974 GB (973,634,978 bytes) | 0.974 GB (973,614,933 bytes) | 2.285 GB (2,285,261,312 bytes) | 320 seconds | [CI run 51064422238, attempt 2](https://github.com/paladini/i-love-open-converter/actions/runs/51064422238) |
| `linux/arm64` | 0.908 GB (908,273,414 bytes) | 0.908 GB (908,253,375 bytes) | 2.143 GB (2,143,170,560 bytes) | 179 seconds | [CI run 51064422238, attempt 1](https://github.com/paladini/i-love-open-converter/actions/runs/51064422238) |

The JSON reports are retained as separate 30-day workflow artifacts and the
same measurements appear in each job summary. The table records the successful
native builds from the linked run; the AMD64 job passed on its second attempt
after a transient upstream HTTP 429. Do not use the outer OCI tar file size as
the registry image size.

Only the full image exists at this stage. Shared-versus-profile-unique layer
bytes cannot be measured until profile images are built. Startup and memory
figures are also unavailable: this CI build has no stable deployment benchmark
or representative workload. These values are intentionally not estimated.

### Proposed budget for maintainer review

Propose a full-profile ceiling of **110% of the measured
architecture-specific baseline** (a 10% maintenance allowance), rounded up to
the next byte:

| Platform | Proposed full-profile ceiling |
| --- | ---: |
| `linux/amd64` | 1.071 GB (1,070,998,476 bytes) |
| `linux/arm64` | 0.999 GB (999,100,756 bytes) |

This is a proposal for maintainer review, not an enforced CI threshold. Do not
set an `images`, `pdf`, or `custom` numeric budget until those images exist and
have their own measured baselines under #36.

## Related architecture decision

See [ADR 0001: Keep the profile boundary inside one application image](adr/0001-image-profile-boundaries.md).
