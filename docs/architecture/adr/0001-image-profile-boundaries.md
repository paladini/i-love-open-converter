# ADR 0001: Keep the profile boundary inside one application image

- **Status:** Proposed for maintainer review
- **Date:** 2026-12-22
- **Context:** [issue #33](https://github.com/paladini/i-love-open-converter/issues/33), [issue #34](https://github.com/paladini/i-love-open-converter/issues/34)
- **Evidence:** [feature profile inventory](../feature-profile-matrix.md), current v1.6.2 source and Compose topology

## Context

The current application accepts 53 operations through one FastAPI web process
and one SQLite-backed worker queue. The web and worker services use the same
image and data volume. The worker runs with no network, while the web process
has the narrowly bounded public-URL conversion path. The full image currently
contains image codecs, Office conversion, OCR, PDF/A validation, HTML
rendering, certificate signing, local translation, and local summarization
dependencies and data.

The goal is to make future image profiles contain only their selected
capabilities without breaking operation validation, job dispatch, UI assets,
offline behavior, or the existing full-image installation. The current import
and dispatch paths are not yet profile-aware; dependency removal is therefore
unsafe until the separate capability-manifest work in #35.

## Decision

Keep the product as an in-process modular monolith and select dependency packs
at image build time. Publish a small canonical set of complete application
images:

- `full`: every currently shipped operation and the compatibility target;
- `images`: the complete image product after its dependencies and rendering
  overlaps have been verified;
- `pdf`: the complete PDF product, including cross-product ingest/rendering
  dependencies required by its workflows;
- `custom`: a deterministic, allow-listed composition of supported packs.

The existing unqualified `latest` tag continues to identify `full`. The web
service and worker for any profile use the same immutable profile tag and
manifest. A profile never installs dependencies or downloads models at
startup. New audio and signing product extensions are not part of this
decision: certificate-backed signing already ships in the current PDF
product, and future audio/sign examples must not be represented as existing
operations.

## Alternatives considered

### Keep one unconditional full image

This preserves today's behavior and is the compatibility baseline, but it
does not let operators avoid unrelated packages and bundled data. Retain it as
the `full` profile and `latest` alias while adding explicit alternatives.

### Split tools into separate web/worker services or images

This could isolate individual tool runtimes, but it would require a new
dispatch boundary, shared job-data protocol, consistent web-to-worker
capability matching, and coordination across the current local SQLite queue.
It would complicate Compose upgrades and shared file handling. A separate
worker image per product could also drift from the web catalog and validation
rules. It conflicts with the current no-network worker contract unless each
new service preserves the same sandbox. No measured size baseline currently
shows that this operational cost is justified.

### Runtime environment-variable package selection

Environment variables cannot remove packages, models, executables, or static
assets already present in an image. They may continue to configure limits or
disable installed features, but image contents must be selected during the
build.

## Consequences and follow-up

- #35 must define a versioned internal capability manifest and ensure catalog,
  API acceptance, and worker dispatch agree before profiles omit code.
- #36 must separate Python, OS/native, model, and UI assets into deterministic
  packs, retain import-time startup without omitted optional packages, and
  exercise full/images/pdf/custom compositions.
- #37 must validate the canonical profiles on amd64 and arm64 before publishing
  profile tags, and keep the web/worker image tag identical.
- Image size budgets must use measured per-architecture report values from the
  matrix document. Shared and profile-unique layer sizes remain unknown until
  separate profile images can be compared.
- Cross-cutting dependencies such as PyMuPDF, Pillow, HTML rendering for SVG,
  and optional OCR must be assigned through tested pack relationships, not
  assumed to belong to one visible product.
- This ADR does not remove or change a dependency, alter `latest`, or authorize
  a release.
