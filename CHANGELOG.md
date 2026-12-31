# Changelog

This changelog records user-facing changes included in each release.

## [Unreleased]

### Added

- Prepare a separate Windows quick-start update with verified download and a preserved prior installation. (#188, @paladini)
- Allow custom PDF form editing without installing OCR or trained language data. (#203, @paladini)

### Changed

- Custom Markdown and Office export builds no longer include OCR automatically. Select `pdf-ocr` explicitly to retain OCR-assisted export and drain existing OCR jobs before upgrading. (#191, @paladini)
- Disable public URL capture by default. Administrators may explicitly enable it with `ALLOW_URL_CAPTURE=1` and the URL-access network overlay. (#192, @paladini)
- Place web on an internal Docker network by default, with a loopback gateway. The worker remains network-isolated. (#192, @paladini)

### Removed

- Remove automatic face and plate blur and the `image-privacy` pack. Select `image-manual-privacy` and mark regions manually instead. Finish queued jobs and preserve inputs before upgrading. (#191, @paladini)

## [1.9.1] - 2026-12-30

### Added

- Make manual region blur available in Essentials without automatic classifiers. (#191, #199, @paladini)
- Add an opt-in model-free build guard for reviewed packs and known trained asset checks. (#194, @paladini)
- Build and verify quick-start release packages against their tagged source on AMD64 and ARM64. (#183, @paladini)
- Add an experimental Windows image converter and installer for developer evaluation. It is not a released distribution. (#144, #179, @paladini)
- Assemble photos into an ordered PDF in Essentials without scanner dependencies. Preserve EXIF orientation on export. (#169, #181, @paladini)

### Changed

- Update pypdf to 7.4.2, including upstream fixes for memory limits and PDF stream handling. (#196, @dependabot)
- Update Uvicorn, XlsxWriter, Playwright and Ruff. (#125, #126, #127, #129, @dependabot)

### Fixed

- Offer the quick-start ZIP on the English and Portuguese product pages when the release asset is available. (#178, @paladini)
- Release invalid HTML render file handles before temporary cleanup on Windows and exercise the renderer limits. (#180, @paladini)
- Exclude nested Python bytecode and caches from local container build contexts. (#182, @paladini)
- Fix uploads on custom image-raster installations without PDF dependencies. (#177, @paladini)
- Verify quick-start checksums with Windows or Unix line endings. (#185, @paladini)

## [1.9.0] - 2026-12-25

### Added

- Start with Essentials for everyday PDF and image conversions without AI models, OCR or URL capture. Existing unqualified tags continue to select Full. (#146, #156, @paladini)
- Limit available operations with `ALLOWED_OPERATIONS` on both the web service and worker. (#157, @paladini)
- See when a result expires and delete it early from the submitting browser. (#155, @paladini)
- Run `sh converter.sh` to start the local app on macOS and Linux. (#160, @paladini)
- Explore the bilingual product site with local screenshots and installation instructions. (#154, @paladini)
- Exercise offline workflows and measure memory, disk use and latency with synthetic inputs. (#159, #166, @paladini)
- Start and stop the local Docker Compose deployment on Windows with a double click. (#148, @paladini)
- Follow the bilingual Essentials walkthrough and compare tested image and PDF workflows. (#170, #171, @paladini)
- See how to continue editing files from a downloaded ZIP. (#176, @paladini)

### Changed

- Discard uploaded inputs after processing and discourage caching of downloads. (#137, @paladini)
- Reuse decoded image buffers to reduce peak memory during photo conversion. (#152, @paladini)
- Observe worker heartbeats without timing races and cancel superseded CI builds on the same ref. (#175, @paladini)

### Fixed

- Select JPEG when opening Convert to JPG, while preserving explicit format choices. (#173, @paladini)
- Restore scripts on packaged tool pages and bundle missing local assets. (#159, #165, @paladini)
- Keep tools usable when browser storage is disabled. (#164, @paladini)
- Report insufficient upload space and clean partial jobs. (#162, @paladini)
- Install the scan runtime in custom image-to-PDF builds. (#158, @paladini)
- Preserve batch ZIP entries when filenames collide, including case differences. (#150, @paladini)

## [1.8.0] - 2026-12-24

### Changed

- Organize the Python backend as a modular monolith with dedicated HTTP routes,
  upload validation, job processing, and conversion dispatch. Preserve the
  capability profiles and existing API and conversion behavior.
- Add static type checking with ty and enforce formatting and type checks in CI.
- Update the default container image tag to 1.8.0.

### Documentation

- Rework the English and Brazilian Portuguese READMEs to position the project
  as a free, open-source, self-hosted version of familiar PDF and image
  workflows, with a clearer feature overview and Docker quick start. Requested
  and reviewed by @paladini.

## [1.7.0] - 2026-12-23

### Added

- Add build-time `full`, `images`, `pdf`, and custom container profiles so administrators can include only the conversion capabilities they need. Publish canonical profiles as multi-architecture images while keeping existing unqualified tags on `full`. Implementation: @paladini.
- Measure compressed OCI payloads, layer sizes, and build times for each canonical profile on AMD64 and ARM64, and document the results in English and Brazilian Portuguese.

### Changed

- Use one versioned capability contract across the catalog, API, and worker so each image profile offers only operations it can run.
- Build and verify all canonical profiles on native AMD64 and ARM64 runners, and publish versioned and moving profile tags.
- Upgrade the container build and artifact upload actions to releases that use the current Node.js 24 runtime.

## [1.6.2] - 2026-12-21

### Security

- Update psd-tools to 1.28.0 to fix [GHSA-hg7h-whjw-w9gj](https://github.com/psd-tools/psd-tools/security/advisories/GHSA-hg7h-whjw-w9gj), which allowed crafted PSD/PSB files to raise unexpected exceptions or cause unbounded allocations during compositing.

### Changed

- Update FastAPI, CTranslate2, rembg, Ruff, and GitHub Actions dependencies.
- Thanks to @dependabot[bot] for these dependency updates.

## [1.6.1] - 2026-12-21

### Changed

- Adopt the approved visual identity across the app and add the reusable brand asset kit.
- Refresh the English and Brazilian Portuguese README screenshots and repository social preview with the approved brand.
- Update Compose, `.env.example`, and README defaults to image tag 1.6.1.

## [1.6.0] - 2026-12-19

### Security

- Bind the unauthenticated Compose web port to host loopback by default, with an explicit address setting for trusted LAN or proxy access.

### Changed

- Show worker availability in Compose health and the browser, explain queued jobs during worker downtime, and keep web/database health reporting separate.

### Fixed

- Point the Compose and quick-start image defaults to release 1.6.0.

## [1.5.0] - 2026-12-15

### Added

- Added a selectable-text editing mode to PDF Edit. It replaces or removes supported text runs, blocks unsafe overlaps, and previews every changed page before download; scanned, signed, tagged, encrypted, or unsupported text remains unchanged with an explanation.
- Added separate PKCS#12 certificate-backed PDF signing and signature integrity reports. Existing certification policies are checked before adding a signature. Certificate trust, revocation and trusted signing time are not evaluated.
- Added visual PDF page extraction as one combined file or a ZIP with one PDF per selected page, plus thumbnail previews with drag and keyboard reordering in Organize PDF. Visual page lists support up to 1,000 pages, per-page ZIPs accept up to 1,000 selected pages, and manual-range guidance is available for larger documents.
- Added A4, Letter, and image-dimension layout presets, orientation choices, and optional margins to Image to PDF and Scan to PDF.
- Added password-protected inputs to PDF merge, split, and organize, with a separate password for each source. Passwords are checked before queueing and handed to the worker once through a short-lived local in-memory broker; expired handoffs fail with a safe re-submit prompt.
- Added per-page previews, conservative perspective correction, manual crop and rotation, and color, grayscale, or black-and-white output to Scan to PDF. Uncertain pages keep their original image unless adjusted.
- Added flexible PDF page numbering: choose all pages, an inclusive page range, or skip initial pages; optionally alternate odd and even page placement for facing-page layouts.
- Added local scan detection and opt-in OCR recommendations for Word, Excel, Markdown, PDF summaries, and translation. OCR uses the selected file and language settings.

## [1.4.1] - 2026-12-14

### Fixed

- Quick start, `.env.example` and `compose.yaml` now install the current release image, 1.4.1, instead of 1.1.0.

## [1.4.0] - 2026-12-14

### Added

- Added a task-first home chooser, catalog search and filter recovery, completion cards for dedicated tools, and compatible next-step suggestions with same-browser file handoff.

### Fixed

- Kept invalid dropped files out of PDF workflows and reset both selected files when starting a new PDF comparison.
- Announced manual handoff recovery and moved keyboard focus to its action when automatic transfer fails.

## [1.3.1] - 2026-12-10

### Changed

- Updated Python runtime, development, and container-build dependencies, including Uvicorn, PyMuPDF, OCRmyPDF, CTranslate2, PyTorch, Transformers, and uv. Updated veraPDF to 1.30.4.
- Updated the Python and Java images used in intermediate build stages and refreshed the GitHub Actions used for builds and releases.
- Install available Debian package updates in the final image and remove the system Python's unused pip. Publish matching multi-architecture images to Docker Hub from the verified GHCR image.
- Updated pytest to a version that fixes CVE-2025-71176 in its Unix temporary-directory handling.

### Known limitations

- OpenCV remains at 4.14 because the 5.x headless package removes the Haar cascade classifier used for face and license-plate detection; upgrading requires a compatible solution for the `pdf2docx` dependency. See #52.
- Debian 13 has not published a stable fix for CVE-2026-6653 in libxml2; Debian tracks it as a minor issue. Image scanning may report additional advisories for which Debian has not yet published fixes.

## [1.3.0] - 2026-12-04

### Added

- **Continue with another tool chaining (`tool-chaining.js`):** after a job succeeds with a single PDF or image output, the result card offers context-aware next tools (Compress, Rotate, Split, Watermark, Protect for PDF; Resize, Crop, Compress, Watermark, Images to PDF for images). Clicking one loads the result directly into the target tool via client-side `IndexedDB` hand-off without extra server storage. Fixes #74.
- **Shared visual region editor (`region-editor.js`):** extracted the interactive `<canvas>` region-drawing module from `image.blur_regions` and reused it in `/tools/pdf-redact` so users can draw redaction rectangles directly on PDF pages alongside the percentage fallback. Fixes #71.
- **Visual watermark placement (`image.watermark` and `/tools/pdf-watermark`):** live preview with pointer/touch dragging, keyboard arrow nudging, a 3×3 snap-point grid synced with the position selector, and a size scale slider (`0.4×–2.0×`) backed by normalized `x`, `y`, and `scale` API options. Fixes #70.
- **PDF page thumbnails grid & per-page rotation:** Split PDF (`pdf.split`) and Rotate PDF (`pdf.rotate`) now render a lazy-loaded grid of page thumbnails (`POST /api/pdf/thumbnails`, 12 pages per window via `IntersectionObserver`). Users can click/Shift+click cards to select page ranges or rotate individual pages with `↺`/`↻` buttons (`rotations` option), synced with the numeric controls. Fixes #67.
- **Drag-and-drop file reordering:** Merge PDF (`pdf.merge`) and Images to PDF (`image.to_pdf`) now support pointer/touch drag-and-drop reordering of file cards alongside keyboard-accessible move up/down buttons, order badges (`#1`, `#2`, …), and lazy-loaded thumbnails. Fixes #68.
- **Resize by percentage, aspect-ratio lock & presets:** `image.resize` now supports switching between **By pixels** and **By percentage** (`1–1000%`, subject to the 40 MP output limit), an aspect-ratio lock toggle (`keep_aspect`), quick size/percentage presets (`25%`, `50%`, `75%`, `150%`, `200%`, `1080p`, `720p`, `1080×1080`, `480px`), and live estimated output dimensions with pre-submit 40 MP validation. Fixes #72.
- **Before/after comparison slider:** after Resize, Compress or Upscale of a single image, the result shows a draggable before/after slider (mouse, touch, or the keyboard-accessible range input) with dimensions and file sizes for both versions. It is skipped for batches and when the output aspect ratio differs, where an overlay would be misleading. Runs entirely in the browser with no new dependency. Fixes #69.
- **Compression result summary:** after Compress PDF and Compress image, the result shows a ring with the percentage saved plus original → new sizes (localized EN/PT-BR). When a file cannot be reduced it says so honestly instead of showing a misleading number. Fixes #73.

## [1.2.0] - 2026-11-26

### Added

- **Interactive visual crop (`image.crop` and `/tools/pdf-crop`):** vendored `Cropper.js` v1.6.2 locally for 100% offline visual cropping with 8 resize handles, dimmed scrim, rule-of-thirds guides, touch support, aspect ratio presets (`Free`, `1:1`, `16:9`, `4:3`), and bidirectional real-time synchronization with the existing numeric coordinate inputs.

## [1.1.0] - 2026-11-26

Substantial UI/UX Studio redesign inspired by iLovePDF and iLoveIMG, preserving 100% local, self-hosted operation.

### Added

- **Studio Workspace (`/`):** 2-column split Studio Workspace above the catalog with dynamic domain-adaptive OKLCH theming (Crimson Coral for PDF tools, Cobalt Indigo for Image tools), URL deep-linking (`?tool=`), and live active-tool SVG badge mirroring.
- **Visual file cards & batch controls:** live image thumbnail previews, folded-corner miniature document sheets with format badges (`PDF`, `RAW`, `PSD`, `HEIC`, `SVG`), tabular file sizes, `+ Add more` batch append button, per-file `×` removal, and `↑`/`↓` ordering for PDF merges.
- **Catalog discovery:** bespoke semantic inline SVG icons across all active PDF and image tools, unclipped wrapping category filter chips on desktop, and an instant client-side tool search bar.
- **Universal dropzone shell:** shared drag-and-drop highlight and file drop support (`tool-shell.js`) across all dedicated `/tools/*` pages.

### Changed

- Unified the sticky `.site-header` (brand SVG emblem, quick `PDF` / `Images` / `All` navigation shortcuts, `100% local` pill, and `EN` / `PT` language switcher) and `.site-footer` across all 19 HTML templates.
- Upgraded typography, contrast, `:focus-visible` outlines, `touch-action: manipulation`, and `360px` mobile responsiveness in accordance with Web Interface Guidelines.

## [1.0.0] - 2026-11-23

The first stable release. This release consolidates the changes shipped since v0.1.0.

### Added

- **PDF workflows:** local OCR, editable PDF form creation with local field suggestions, extractive and abstractive local summaries, offline Portuguese/English translation, selectable compression profiles, batch compression, and batch rotation.
- **PDF exports:** Word, PowerPoint, Excel, Markdown, and embedded-image exports. Scanned PDFs can use local OCR before Word or Excel export; Markdown and extracted images are packaged as ZIP files.
- **Web and document conversion:** convert local HTML and public URLs to PDF or images, and scan documents into PDFs. URL fetching is bounded to public HTTP(S) resources and the rendering worker remains offline.
- **Image formats and tools:** convert HEIC/HEIF, camera RAW, SVG, and PSD files locally; create animated GIFs from ordered JPEGs; blur plates and user-selected regions; and add sticker overlays in the photo editor.
- **Runtime reliability:** added native conversion smoke checks to container builds and expanded conversion-path, invalid-input, and job-matrix coverage. Added bounds and isolation for untrusted image and document processing.
- **Project documentation:** refreshed the English and Brazilian Portuguese READMEs, added screenshots and social preview artwork, and added community health and dependency update files.

### Changed

- Set English as the default interface language while retaining Brazilian Portuguese.
- Improved local PDF summary generation and PDF/image batch workflows.
- Updated the container build to include the local summary model and runtime conversion checks.

### Fixed

- Hardened temporary-file access, upload limits, image decoder resource use, document conversion isolation, and public URL validation.
- Allowed isolated workers to load packages from the active Python environment while keeping their filesystem rules limited to that runtime and each job's temporary directory.
- Addressed conversion edge cases found during feature reviews, including image allocation limits, PDF summary ranking, and editor overlays.
