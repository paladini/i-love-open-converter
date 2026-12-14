# Guided Tool Journey Design

**Spec**: `.specs/features/guided-tool-journey/spec.md`
**Approach**: Incremental shared journey layer across the existing home studio and tool pages - user: "Você decide; cubra o objetivo completo por etapas."
**Chosen over**: A single data-driven renderer for every route - it would migrate bespoke editors and form contracts without improving the approved scope enough to justify the regression risk. Reworking only the home studio - it would leave the dedicated tool routes and result handoff inconsistent.
**Breaks if**: Existing dedicated tools stop exposing a declared primary file input and a recognized result link; each route must keep or explicitly declare those hooks for the shared adapter.
**Reviewed**: review.md

---

## Architecture Overview

Keep each conversion operation, dedicated editor, and backend route in place. The home page becomes neutral until a visitor chooses a tool, while the existing catalog and studio continue to render the selected operation. Extend the shared dedicated-page shell so its routes expose the same completion actions and can consume the existing local handoff. `ToolChaining` remains the single owner of output compatibility and IndexedDB staging.

```mermaid
flowchart TD
    A[Home opens without a recognized tool] --> B[Localized chooser and four starter actions]
    B --> C[Search aliases or select catalog card]
    C --> D[Existing studio form and options]
    D --> E[Existing same-origin job API]
    E --> F[Queue and processing status]
    F --> G[Existing result with filename and download]
    G --> H{Compatible next tool?}
    H -->|Yes| I[Fetch output from same origin]
    I --> J{IndexedDB handoff succeeds?}
    J -->|Yes| K[Open destination and consume once]
    J -->|No| L[Keep download visible and offer manual upload path]
    H -->|No| M[Start another file]
    K --> N[Dedicated tool shell and existing form]
    N --> E
```

Home selection, category state, alias matching, and the visible result count stay in `app.js`, which already owns the catalog and studio. The dedicated pages continue owning their conversion-specific fields and status copy. Their shared `tool-shell.js` watches the known result-link IDs, reads the lightweight job-status response for output names, and mounts common completion controls. It uses the first file input in the route form and derives the current operation from the existing `main[data-tool]`, `main[data-action]`, or Office form family metadata. On routes that do not already load `tool-chaining.js`, the shell adds that same-origin classic script once and waits for its load before consuming a handoff or rendering actions; it scans existing result links after loading to cover a route that finished first. The UI fetches only same-origin job JSON and output URLs; it adds no backend endpoint or external dependency.

## Code Reuse Analysis

| Component | Location | How to Use |
| --- | --- | --- |
| Home studio selection and per-operation form | `src/i_love_open_converter/static/js/app.js#selectTool` | Keep the existing option visibility, file acceptance, domain theme, URL selection, and tool card state; call it from starter actions and catalog cards. |
| Home catalog filters | `src/i_love_open_converter/static/js/app.js#filterCatalog` | Add normalized bilingual aliases, accessible category state, visible-result announcements, and empty-result recovery to the current client-side filter. |
| Home job completion | `src/i_love_open_converter/static/js/app.js#renderResult` | Preserve image/PDF summaries and the existing download while using the shared compatibility map for next actions. |
| Home job polling | `src/i_love_open_converter/static/js/app.js#pollJob` | Preserve queued, processing, failure, and success transitions in the existing form. |
| Dedicated upload shell | `src/i_love_open_converter/static/js/tool-shell.js` | Extend the shared drag-and-drop shell with primary-input handoff consumption and result observation. |
| Local file handoff | `src/i_love_open_converter/static/js/tool-chaining.js#renderNextTools` | Extend its compatibility list, one-click guard, staging-failure fallback, and result actions. |
| IndexedDB handoff lifecycle | `src/i_love_open_converter/static/js/tool-chaining.js#saveHandoff` | Retain the single pending record, five-minute lifetime, and local-only file bytes; clear expired records when checked. |
| Single-use handoff | `src/i_love_open_converter/static/js/tool-chaining.js#consumeHandoff` | Consume through the existing read-write transaction and reject stale records. |
| Destination file selection | `src/i_love_open_converter/static/js/tool-chaining.js#populateFileInput` | Assign the staged file to the destination's declared primary input and dispatch its existing change event. |
| Dedicated job metadata | `src/i_love_open_converter/main.py#job_status` | Use its existing same-origin JSON response to retrieve output names after a dedicated download link appears. |
| UI browser coverage | `tests/test_mobile_ui.py` | Add the approved chooser, search, success, handoff, fallback, and responsive journeys using its existing ephemeral Uvicorn/Playwright setup. |

| System | Integration Method |
| --- | --- |
| Home template and catalog | Add starter actions, empty-state recovery, live count, and declared aliases without changing the 50-card contract. |
| Dedicated tool templates | Preserve each route's form and input. The shared adapter recognizes `#download`, `#download-link`, and Office's `#office-download`; it selects the route's first file input as the primary input. Normalize the PDF watermark/page-number and password/unlock operation IDs from the existing `main[data-tool]` and `main[data-action]` metadata, and read Office family from `#office-form[data-family]`. |
| Existing jobs API | Read `GET /api/jobs/{job_id}` only after an existing `GET /api/jobs/{job_id}/download` link becomes visible; do not change job submission, processing, or download routes. |
| Existing styling | Add localized completion and fallback styles to `static/css/app.css`; retain the current brand, theme colors, and local assets. |

## Components

### Home Tool Discovery

- **Purpose**: Present a neutral first-use chooser and make every available catalog tool searchable by task language.
- **Location**: `src/i_love_open_converter/static/js/app.js` (existing), `src/i_love_open_converter/templates/index.html` (existing)
- **Interfaces**:
  - `selectTool(operation, userInitiated)` - keep as the single home transition into the existing form.
  - `filterCatalog()` - match visible labels and local PT-BR/English aliases after Unicode accent normalization.
  - `showToolChooser()` - show the starter actions and catalog with no active operation when the query has no recognized `tool` value.
- **Dependencies**: Existing catalog cards, localization messages, `operationTitles`, domain themes, and studio form controls.
- **Reuses**: `src/i_love_open_converter/static/js/app.js#selectTool`, `src/i_love_open_converter/static/js/app.js#filterCatalog`.

### Shared Dedicated-Tool Journey Adapter

- **Purpose**: Add consistent success actions and same-origin handoff to dedicated tools while preserving their forms, options, and status/error behavior.
- **Location**: `src/i_love_open_converter/static/js/tool-shell.js` (existing)
- **Interfaces**:
  - `observeResult({operation, input, downloadLink})` - when one of `#download`, `#download-link`, or `#office-download` becomes visible, derive the status URL from the same-origin `/api/jobs/{id}/download` path, read the job JSON, keep the route's download action, and mount the shared completion controls.
  - `consumeRouteHandoff(input)` - consume one unexpired staged file into the route's declared input; otherwise leave manual upload ready.
  - `startAnotherFile(input)` - open the route's existing file picker without clearing operation options or the current download.
- **Dependencies**: The route's first `input[type=file]`, `#download`, `#download-link`, or `#office-download`, existing `main[data-tool]`, `main[data-action]` or `#office-form[data-family]` metadata, local job-status JSON, and `window.ToolChaining`.
- **Reuses**: `src/i_love_open_converter/static/js/tool-chaining.js#renderNextTools`, `src/i_love_open_converter/static/js/tool-chaining.js#consumeHandoff`, `src/i_love_open_converter/static/js/tool-chaining.js#populateFileInput`.

At initialization the shell checks `window.ToolChaining`. If missing, it appends one classic script element with `src="/static/js/tool-chaining.js"`, waits for `load`, and then initializes; a failed load leaves the conversion route's controls untouched and its current download available. `pdf-tool.html` adds the shell after its existing `tool-chaining.js` include, so it does not fetch the helper twice.

### Compatible Next-Tool Handoff

- **Purpose**: Offer up to four destinations that accept the output and transfer it once through the browser's same-origin IndexedDB store.
- **Location**: `src/i_love_open_converter/static/js/tool-chaining.js` (existing)
- **Interfaces**:
  - `suggestNextTools(filename, currentTool)` - derive compatible destinations from the output extension and exclude the current operation.
  - `renderNextTools({container, downloadUrl, filename, currentTool, lang, onSelectHomeTool})` - show related actions, prevent duplicate clicks, and expose a download-plus-manual-upload fallback if fetch or IndexedDB staging fails.
  - `saveHandoff(file)` / `consumeHandoff()` - retain one file for one use within five minutes and remove it on consumption or stale-record cleanup.
- **Dependencies**: Current PDF/image tool map, IndexedDB, `File`, `DataTransfer`, local destination routes, and the existing download endpoint.
- **Reuses**: `src/i_love_open_converter/static/js/tool-chaining.js#suggestNextTools`, `src/i_love_open_converter/static/js/tool-chaining.js#saveHandoff`, `src/i_love_open_converter/static/js/tool-chaining.js#consumeHandoff`, `src/i_love_open_converter/static/js/tool-chaining.js#populateFileInput`.

The output-extension matrix is explicit; filter out the current operation and cap each visible list at four:

| Output extension | Compatible existing destination operations |
| --- | --- |
| `.pdf` | `pdf.compress`, `pdf.rotate`, `pdf.split`, `pdf.watermark`, `pdf.protect` |
| `.jpg`, `.jpeg`, `.png`, `.webp` | `image.resize`, `image.crop`, `image.compress`, `image.to_pdf` |
| `.gif` | `image.convert`, `image.to_pdf` |
| `.svg` | `image.from_svg` |
| `.docx` | `office.word_to_pdf` at `/tools/office-to-pdf/word` |
| `.xlsx` | `office.excel_to_pdf` at `/tools/office-to-pdf/excel` |
| `.pptx` | `office.powerpoint_to_pdf` at `/tools/office-to-pdf/powerpoint` |
| `.zip`, `.txt`, `.md` | No existing destination accepts these output containers or text formats. |

## Data Models

```typescript
interface ToolSearchAliases {
  operation: string;
  pt: string[];
  en: string[];
}

interface NextToolAction {
  tool: string;
  href: string; // same-origin path
  pt: string;
  en: string;
  acceptedExtensions: string[];
}

interface HandoffRecord {
  file: File;
  name: string;
  type: string;
  createdAt: number;
}

interface JobOutputMetadata {
  name: string;
  size_bytes: number;
}

interface JobStatus {
  state: "succeeded";
  download_url: string;
  files: JobOutputMetadata[];
}

interface ToolCompletion {
  operation: string;
  downloadUrl: string;
  output?: JobOutputMetadata;
}
```

## Error Handling Strategy

| Error Scenario | Handling | User Impact |
| --- | --- | --- |
| Search has no match | Show the localized empty state and a control that clears the search and selects All. | The visitor can recover without reloading. |
| Existing conversion fails | Keep its current input and options; retain the route's localized status/error text and re-enable its existing submit action for retry. | The visitor can retry or replace the file. |
| Result-link metadata cannot be read | Keep the route's current download visible, show generic completion controls, and omit the filename or next-tool suggestions that cannot be confirmed. | Download and start-another remain available. |
| Download fetch or IndexedDB staging fails | Do not navigate automatically; leave the original result downloadable and show a destination link beside manual-download instructions. | The visitor downloads the result and uploads it on the destination page. |
| Download URL is cross-origin or malformed | Refuse to fetch/stage it and use the manual fallback. | No file bytes leave the application origin. |
| Shared shell cannot load `tool-chaining.js` | Leave the route's existing result link and file input unchanged; omit next-tool actions. | The visitor can still download the output and start another file. |
| Handoff is missing, expired, or IndexedDB is unavailable | Delete a stale record when read; leave the destination uploader available and show the manual path when the failure follows a next-tool action. | The visitor can use the destination with an ordinary upload. |
| Two next-tool actions are activated before navigation | Lock the suggestion group after the first activation and ignore subsequent clicks. | Only the selected destination consumes the pending file. |

## Risks & Concerns

| Concern | Location (file:line) | Impact | Mitigation |
| --- | --- | --- | --- |
| The home script initializes `currentOperation` to `image.convert` and falls back to that operation in `selectTool`. | `src/i_love_open_converter/static/js/app.js:223`, `src/i_love_open_converter/static/js/app.js:353` | A neutral first-use state can accidentally expose image-specific controls or an active card before the visitor chooses. | Keep the converter panel hidden until a valid query, starter action, or card selection calls `selectTool`; render no active card in the chooser state. |
| Search currently matches only the rendered card text. | `src/i_love_open_converter/static/js/app.js:495` | Visitors searching by task phrasing or the other language may not find an existing operation. | Match a bounded, curated PT-BR/English alias map in the same browser filter and normalize diacritics. |
| Home chaining stages a file after a fetch but permits another suggestion click while the first is pending. | `src/i_love_open_converter/static/js/tool-chaining.js:117`, `src/i_love_open_converter/static/js/tool-chaining.js:150` | Two destination clicks can replace the single pending record or navigate to a different destination. | Disable every suggestion after one click and make staging failure stay on the result page with manual fallback. |
| Dedicated pages each own a result link; Office-to-PDF uses `#office-download`, the generic PDF tool uses `#download-link`, and other dedicated routes use `#download`. | `src/i_love_open_converter/templates/office-to-pdf.html:6`, `src/i_love_open_converter/templates/pdf-tool.html:42`, `src/i_love_open_converter/templates/pdf-to-word.html:4` | A shared completion adapter can miss a result or populate the wrong input if route hooks are ambiguous. | Support all three observed link selectors and use the first file input as the route's primary handoff input. |
| Conversion-coverage tests enforce exact catalog and form-option inventories. | `tests/test_api.py:1041`, `tests/test_conversion_coverage.py:545` | Home markup changes could silently remove a tool card or leave a form option unregistered. | Keep all 50 `.tool-card` entries, preserve existing control IDs and options, and run the existing browser and conversion-coverage gates. |

## Tech Decisions

| Decision | Choice | Rationale |
| --- | --- | --- |
| Frontend architecture | Extend current `app.js`, `tool-shell.js`, and `tool-chaining.js` | These already own the home form, common dedicated upload behavior, and browser-local handoff. Reusing them avoids an additional framework or parallel state store. |
| Dedicated output-name lookup | Read the existing job-status JSON after a result link appears | `GET /api/jobs/{job_id}` already returns output names; this avoids downloading the result just to learn its filename. |
| Compatibility filtering | Keep an explicit extension-to-tool compatibility map | Only show destinations whose existing input accepts the generated format, with a four-action maximum. |
| File transfer boundary | Keep IndexedDB and all result fetches same-origin | This retains the approved local-first boundary and avoids a server upload/download relay. |
| Dedicated job status lookup | Match the visible same-origin download URL `/api/jobs/{id}/download`, fetch `/api/jobs/{id}`, and read the first `files` entry for the displayed filename | The existing route scripts retain `status_url` privately, while the status endpoint exposes the output names. |
| Selection defaults | Keep internal operation defaults for existing code paths but hide the operation form until the visitor chooses | This satisfies the neutral home state while limiting changes to conversion-specific option logic. |
| Dependency policy | Use browser APIs and existing static assets only | The project is self-hosted and local-first; another framework or remote asset would add weight and deployment risk without helping this journey. |
