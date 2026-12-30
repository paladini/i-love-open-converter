![I Love Open Converter campaign banner](brand/media/exports/campaign-hero-en.png)

# Launch readiness

**Hold the announcement until the release gates below pass.** Start with
people who want to handle a sensitive PDF or photo batch at home. Then show
how a team administrator can limit the tools installed on a private server.

## What to demonstrate

Use the [iLovePDF catalog](https://www.ilovepdf.com/) and
[iLoveIMG catalog](https://www.iloveimg.com/) as task references. Compare
outputs on synthetic inputs. Avoid promises of parity or affiliation.

| Task | Essentials 1.9.1 candidate | Acceptance or gap |
| --- | --- | --- |
| Merge, split, reorder or compress PDFs | Included | Check page count, fidelity, selectable text and size |
| Compress, crop, resize and convert photos | Included | Check orientation, transparency, dimensions and batch filenames |
| Convert photos to PDF | Included in candidate | Verify ordered export in the released image. Scanner workflows remain excluded. |
| Blur selected image regions | Included in candidate | Verify selection, result and download without automatic classifiers. |
| Office conversion, OCR, summaries and translation | Omitted | PDF and full include trained models |
| Background removal | Omitted | Images and full include trained models |
| Automatic face and plate blur | Omitted | Removed from the next version; select regions manually |
| Convert a public web address | Omitted | URL capture on supported builds makes outbound requests |

Essentials is published from [1.9.0](https://github.com/paladini/i-love-open-converter/releases/tag/v1.9.0) in GHCR and Docker Hub for AMD64 and ARM64. The quick-start ZIP and its checksum are attached to that release. The 1.9.1 candidate adds basic photo export. Verify its images and quick-start ZIP before the announcement. Read the [profile guide](deployment-profiles.md), keep version tags pinned and drain queues before switching profiles. Never silently install a model-enabled fallback. Only Essentials omits trained models among the standard profiles.

## Delivery sequence

Work within a phase can proceed independently. Record commit, image digest,
OS, fixtures and results in each issue. A failed gate holds the announcement.
Closed issues record completed work. Validate the exact release intended for a demonstration.

| Phase and owner | Issues | Required evidence |
| --- | --- | --- |
| 1 · Runtime | [#135](https://github.com/paladini/i-love-open-converter/issues/135), [#147](https://github.com/paladini/i-love-open-converter/issues/147), [#149](https://github.com/paladini/i-love-open-converter/issues/149), [#151](https://github.com/paladini/i-love-open-converter/issues/151) | Run image compression and PDF merge without network. Reject omitted routes and jobs. Verify ZIP contents on Windows. Keep scan out of Essentials. |
| 1 · Privacy | [#134](https://github.com/paladini/i-love-open-converter/issues/134), [#139](https://github.com/paladini/i-love-open-converter/issues/139) | Discard inputs after terminal writes. Display server expiry and enforce it on read. Test creator-only deletion, concurrent downloads, failure, restart and cleanup retries. |
| 1 · Administration | [#140](https://github.com/paladini/i-love-open-converter/issues/140) | Apply one policy across catalog, chaining, previews, submission and worker. Show a restricted instance. |
| 2 · Quality | [#138](https://github.com/paladini/i-love-open-converter/issues/138), [#142](https://github.com/paladini/i-love-open-converter/issues/142) | Fail on unexpected outbound requests. Publish benchmark fixtures, limits and measurements. |
| 2 · Distribution | [#136](https://github.com/paladini/i-love-open-converter/issues/136), [#141](https://github.com/paladini/i-love-open-converter/issues/141) | Both registries and architectures were verified for 1.9.0. The published ZIP passed [automated Linux AMD64 and ARM64 checks](https://github.com/paladini/i-love-open-converter/actions/runs/52637109547). Clean-host user trials, updates, rollback and uninstall on Windows, macOS and Linux remain open under #141. |
| 3 · Design | [#143](https://github.com/paladini/i-love-open-converter/issues/143) | Validate keyboard, narrow layouts and errors in English and Brazilian Portuguese. Capture the tested release. |
| After launch · Desktop and product | [#144](https://github.com/paladini/i-love-open-converter/issues/144), [#145](https://github.com/paladini/i-love-open-converter/issues/145) | Use voluntary feedback to prioritize native signed installers and missing workflows. |

## Architecture and measurement

- Keep one web service and an isolated worker. Build packs define the maximum
  capabilities. At startup intersect those with the admin allowlist. Reject
  unknown entries and compare policy fingerprints on worker heartbeat. Stop
  accepting jobs on mismatch. Keep configuration outside the public UI.
- Keep loopback as the personal default. Document an authenticated proxy for
  shared servers. Never put admin secrets in browser storage. Check browser,
  web and worker requests during idle time, success, failures and downloads.
  Use local reports and synthetic fixtures. No analytics SDK or crash reporter.
- Reserve disk space before accepting work. Limit decoded pixels, page count,
  scratch space and concurrency separately from compressed bytes. Stream large
  outputs where possible. Keep one worker until peak load is measured.
- Run a small JPEG batch, a 12 MP photo and a multipage PDF on fixed hardware.
  Report cold start separately from p50 and p95 over 30 warm jobs. Record peak
  RAM, temporary storage and cleanup time. Separate registry transfer from
  installed layers. Investigate regressions above 10%. Require correct output
  before accepting a speedup.

## Rehearsal and launch

1. Recruit five first-time users per OS. Measure download to first saved
   result, separating Docker setup. Target four unassisted completions per OS
   out of five. Obtain consent outside the app. Block on any data loss.
2. Record a 45-second silent walkthrough. Launch on Windows, compress photos,
   merge PDFs, download, show expiry and deletion, then the restricted catalog.
   Only record shipped functionality with synthetic filenames.
3. Use the [approved mark](../src/i_love_open_converter/static/brand/mark.png),
   [campaign artwork](brand/media/exports/campaign-open-graph-en.png) and
   [brand guide](brand/brand-guidelines.md). Include alt text and check legibility
   at phone width.
4. Check release notes, pinned downloads, checksums, bilingual guides and support
   links from a fresh browser. Retain a known good image and backup before
   migration. On failure stop intake, drain jobs and restore compatible data
   and image together.
5. Assign support coverage on launch day and after 24 and 72 hours. Route
   sensitive reports through the [security policy](../SECURITY.md). Request
   redacted diagnostics only. Use voluntary reports to identify and track specific follow-up issues.

## Candidate listing after verification

**Free, self-hosted PDF and image tools for your own computer**

Merge PDFs, resize photos and compress batches in your browser. Run Essentials
on your own hardware without an account, AI models or app telemetry. Choose
which tools your team can use. The software is open source under AGPL-3.0-only.
You supply the machine and storage. Docker is required for this installation.

Check every claim against the released build. Avoid promises about future
pricing, free hosting, secure disk erasure or offline operation across all editions.
