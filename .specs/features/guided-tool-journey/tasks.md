# Guided Tool Journey Tasks

## Execution Protocol (MANDATORY -- do not skip)

Implement these tasks with the `tlc-spec-driven` skill: activate it by name and follow its Execute flow and Critical Rules. Do not search for skill files by filesystem path. If the skill cannot be activated, STOP and tell the user.

---

**Spec**: `.specs/features/guided-tool-journey/spec.md`
**Design**: `.specs/features/guided-tool-journey/design.md`
**Status**: Approved
**Approved**: 2026-12-13 - user: "Tá porra, e você não vai executar até o fim essa merda? Com subagentes? Compactar contexto, etc.?" - hash: 1708aa2d2e4f
**Amended**: 2026-12-13 - Record the current Windows-platform skip count from the final repository suite. - hash: 83bd6485b514
**Build**: none - no JavaScript bundle or type-check command exists; `uv run ruff check .`; `uv run ruff format --check tests/test_api.py tests/test_mobile_ui.py tests/test_tool_chaining.py`; `uv run pytest -q -rs`

## Test Coverage Matrix

Rules read: `AGENTS.md`, `CONTRIBUTING.md`, `README.md`, `.github/workflows/ci.yml`, `pyproject.toml`, `.specs/codebase/TESTING.md`

| Layer | Paths | Tests | Coverage Expectation | Test Location |
| --- | --- | --- | --- | --- |
| Browser UI | `src/i_love_open_converter/templates/*.html`, `src/i_love_open_converter/static/js/*.js`, `src/i_love_open_converter/static/css/*.css` | e2e | PT-BR/English interactions, exact chooser and filter states, success/failure/retry, same-origin transfer, local asset requests, and 360 px/1280 px layout | `tests/test_mobile_ui.py`, `tests/test_tool_chaining.py`, `tests/test_conversion_coverage.py` |

## Gate Check Commands

| Level | When to Use | Command |
| --- | --- | --- |
| quick | Focused browser behavior in one task | `uv run pytest tests/test_mobile_ui.py -vv -rs -k "neutral_chooser"` |
| full | Browser or template integration behavior | `uv run pytest tests/test_mobile_ui.py tests/test_tool_chaining.py tests/test_conversion_coverage.py -vv -rs` |
| build | Final feature gate | `uv run ruff check . && uv run ruff format --check tests/test_api.py tests/test_mobile_ui.py tests/test_tool_chaining.py && uv run pytest -q -rs` |

## Tasks

### Phase 1: Guided Journey

#### T1: Start at a neutral tool chooser

**What**: Hide the image operation until the visitor selects a starter action, catalog tool, or recognized `tool` query, and add the four approved starter actions.
**Files**:
- Modify: `src/i_love_open_converter/templates/index.html`
- Modify: `src/i_love_open_converter/static/js/app.js`
- Test: `tests/test_mobile_ui.py`
**Depends on**: None
**Requirement**: JRN-01, JRN-02, JRN-03
**Reuses**: `src/i_love_open_converter/static/js/app.js#selectTool`
**Tests**: e2e
**Gate**: quick
**Done when**:
- [x] No recognized tool query shows no active tool card and no image upload controls; each of the four starter actions selects or opens its named existing tool.
- [x] A recognized `tool` query and a catalog selection show the matching existing form, file types, options, and domain theme.
- [x] Gate passes: `uv run pytest tests/test_mobile_ui.py -vv -rs -k "neutral_chooser"`

#### T2: Find tools by task language and recover from empty results

**What**: Extend catalog search with curated PT-BR/English task aliases and make filters, counts, focus, and no-result recovery accessible.
**Files**:
- Modify: `src/i_love_open_converter/templates/index.html`
- Modify: `src/i_love_open_converter/static/js/app.js`
- Modify: `src/i_love_open_converter/static/css/app.css`
- Test: `tests/test_mobile_ui.py`
**Depends on**: T1
**Requirement**: JRN-04, JRN-05, JRN-06, JRN-07, JRN-08, JRN-09
**Reuses**: `src/i_love_open_converter/static/js/app.js#filterCatalog`
**Tests**: e2e
**Gate**: full
**Done when**:
- [x] PT-BR `diminuir tamanho` and `juntar PDF`, and English `remove background`, find matching existing tools without a network request.
- [x] Empty results show a localized recovery control; activating it clears search and sets the All category chip to `aria-pressed="true"`.
- [x] Every category chip exposes its selected state, result-count changes are announced, and keyboard focus remains visible and usable.
- [x] Gate passes: `uv run pytest tests/test_mobile_ui.py tests/test_conversion_coverage.py -vv -rs`

#### T3: Complete and continue from dedicated tool pages

**What**: Add the shared completion and handoff actions to dedicated tools, including Office's result link, output names, single-use expiry, and the manual fallback.
**Files**:
- Modify: `src/i_love_open_converter/static/js/tool-shell.js`
- Modify: `src/i_love_open_converter/static/js/tool-chaining.js`
- Modify: `src/i_love_open_converter/templates/pdf-tool.html`
- Test: `tests/test_mobile_ui.py`
- Test: `tests/test_tool_chaining.py`
**Depends on**: T1
**Requirement**: JRN-10, JRN-11, JRN-12, JRN-13, JRN-14, JRN-15, JRN-16, JRN-17, JRN-20
**Reuses**: `src/i_love_open_converter/static/js/tool-chaining.js#renderNextTools`, `src/i_love_open_converter/static/js/tool-chaining.js#consumeHandoff`, `src/i_love_open_converter/static/js/tool-chaining.js#populateFileInput`, `src/i_love_open_converter/main.py#job_status`
**Tests**: e2e
**Gate**: full
**Done when**:
- [x] PDF-tool, Office-to-PDF, and other dedicated result links show the output filename when returned by `GET /api/jobs/{id}`, a working download, and a control to choose another file without resetting operation options.
- [x] Queued/processing status, failure with retained input and retry, and the existing operation/form values remain intact on home and dedicated routes.
- [x] Compatible PDF, raster, SVG, DOCX, XLSX, and PPTX destinations are suggested only when applicable; a successful handoff is consumed once within five minutes, and failed staging leaves both manual-download and destination-upload actions usable.
- [x] File fetches and uploads remain same-origin, the handoff destination field receives the selected output, and stale records are rejected and cleared when checked.
- [x] Gate passes: `uv run pytest tests/test_mobile_ui.py tests/test_tool_chaining.py tests/test_conversion_coverage.py -vv -rs` (177 passed in 90.40s)

#### T4: Keep the completion flow clear on small screens

**What**: Style the shared completion, download, start-another, and fallback actions so they remain readable and reachable on mobile and desktop.
**Files**:
- Modify: `src/i_love_open_converter/static/css/app.css`
- Test: `tests/test_mobile_ui.py`
**Depends on**: T3
**Requirement**: JRN-18, JRN-19
**Reuses**: Existing `.job-status`, `.download-button`, and `.next-tools-bar` styles in `src/i_love_open_converter/static/css/app.css`
**Tests**: e2e
**Gate**: full
**Done when**:
- [x] Home and dedicated result states fit 360 px and 1280 px viewports without horizontal overflow, with each primary action reachable.
- [x] Browser requests for fonts, scripts, and icons stay on the application origin; the result flow uses no external UI assets.
- [x] Gate passes: `uv run pytest tests/test_mobile_ui.py -vv -rs` (19 passed in 53.64s)

#### T5: Close independent verifier findings

**What**: Tighten recognized-query, completion, status, operation-contract, and five-minute expiry proofs identified by independent verification.
**Files**:
- Modify: `src/i_love_open_converter/static/js/tool-chaining.js`
- Test: `tests/test_mobile_ui.py`
- Test: `tests/test_tool_chaining.py`
**Depends on**: T1, T3, T4
**Requirement**: JRN-03, JRN-10, JRN-11, JRN-13, JRN-16
**Reuses**: Existing chooser, dedicated completion, and handoff flows
**Tests**: e2e
**Gate**: full
**Done when**:
- [x] Recognized-query selection proves its domain, accepted formats, and options; dedicated completion and queued states prove the start-another action and accessible status semantics; the integrated journey proves accepted formats and the submitted operation.
- [x] Handoffs remain available at five minutes minus one millisecond and expire at five minutes; consumed and expired records cannot be reused.
- [x] Focused verifier-remediation gate passes: 7 browser cases passed; full guided-flow gate passes 177 cases.
- [x] All focused UI and handoff tests pass.

#### T6: Prove the full guided journey in one browser test

**What**: Add one end-to-end Playwright scenario that walks the approved chooser, bilingual search, empty-state recovery, conversion result, compatible handoff, manual fallback, and responsive layout.
**Files**:
- Test: `tests/test_mobile_ui.py`
- Test: `tests/test_api.py`
- Test: `tests/test_tool_chaining.py`
**Depends on**: T1, T2, T3, T4, T5
**Requirement**: JRN-01, JRN-02, JRN-03, JRN-04, JRN-05, JRN-06, JRN-07, JRN-08, JRN-09, JRN-10, JRN-11, JRN-12, JRN-13, JRN-14, JRN-15, JRN-16, JRN-17, JRN-18, JRN-19, JRN-20
**Reuses**: `tests/test_mobile_ui.py#_serve_app`
**Tests**: e2e
**Gate**: build
**Done when**:
- [x] A browser test performs the listed user gestures and asserts visible states, file handoff/fallback, same-origin requests, and 360 px/1280 px reachability.
- [x] Existing form-inventory and operation-contract tests remain unchanged and pass.
- [x] Feature build gate passes: `uv run ruff check .`, `uv run ruff format --check tests/test_api.py tests/test_mobile_ui.py tests/test_tool_chaining.py`, and `uv run pytest -q -rs` (full suite passed with 16 platform-dependent skips). The repository-wide formatter currently reports 30 unrelated pre-existing files.

## Checks

**Run browser**: `uv run pytest tests/test_mobile_ui.py tests/test_tool_chaining.py tests/test_conversion_coverage.py -vv -rs`

**C1** - Without a recognized `tool` query, the home page has no active tool card or image upload controls (JRN-01)
Proof: run browser | tests/test_mobile_ui.py::test_home_shows_neutral_chooser_and_starter_actions PASSED

**C2** - The chooser shows the four approved actions and each opens its named existing tool (JRN-02)
Proof: run browser | tests/test_mobile_ui.py::test_home_shows_neutral_chooser_and_starter_actions PASSED

**C3** - A starter, catalog card, or recognized query opens the matching existing title, theme, accepted file types, and options (JRN-03)
Proof: run browser | tests/test_mobile_ui.py::test_home_shows_neutral_chooser_and_starter_actions PASSED

**C4** - PT-BR and English task aliases find the matching existing tool without a network request (JRN-04)
Proof: run browser | tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results PASSED

**C5** - A search/category combination with no available tools shows a localized empty-result message (JRN-05)
Proof: run browser | tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results PASSED

**C6** - Empty-result recovery clears search and selects the All category (JRN-06)
Proof: run browser | tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results PASSED

**C7** - Every category chip exposes whether it is selected with `aria-pressed` (JRN-07)
Proof: run browser | tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results PASSED

**C8** - Search and category changes announce the current visible-tool count through a live region (JRN-08)
Proof: run browser | tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results PASSED

**C9** - Search, filters, starter actions, and catalog cards are keyboard reachable with visible focus (JRN-09)
Proof: run browser | tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results PASSED

**C10** - A successful downloadable operation displays its output name when available, a primary download, and a control to start another file (JRN-10)
Proof: run browser | tests/test_mobile_ui.py::test_dedicated_result_metadata_for_all_link_hooks PASSED

**C11** - Queued and processing job states are announced through an accessible status region (JRN-11)
Proof: run browser | tests/test_mobile_ui.py::test_dedicated_tool_queued_processing_and_failure_states PASSED

**C12** - A failed operation keeps its input available and lets the visitor retry or replace it (JRN-12)
Proof: run browser | tests/test_mobile_ui.py::test_dedicated_tool_completion_and_retry PASSED

**C13** - Choosing a tool preserves its existing form controls, option values, accepted formats, and operation identifier (JRN-13)
Proof: run browser | tests/test_mobile_ui.py::test_full_guided_tool_journey PASSED

**C14** - Compatible PDF, raster, SVG, DOCX, XLSX, and PPTX outputs show at most four existing destinations that accept them (JRN-14)
Proof: run browser | tests/test_tool_chaining.py::test_compatible_output_matrix_covers_supported_outputs PASSED

**C15** - Activating a compatible action stages the successful output and selects it in the destination's matching file input (JRN-15)
Proof: run browser | tests/test_tool_chaining.py::test_continue_with_another_tool_chaining PASSED

**C16** - A staged file is consumed once within five minutes and a stale handoff cannot be reused (JRN-16)
Proof: run browser | tests/test_tool_chaining.py::test_handoff_is_single_use_and_expires PASSED

**C17** - If staging fails, the current download remains available and a manual destination upload path is shown (JRN-17)
Proof: run browser | tests/test_tool_chaining.py::test_handoff_fallback_keeps_manual_actions PASSED

**C18** - Home and dedicated result actions remain reachable at 360 px and 1280 px without horizontal overflow (JRN-18)
Proof: run browser | tests/test_mobile_ui.py::test_guided_completion_responsive_and_local PASSED

**C19** - Fonts, scripts, and icons load from the application origin (JRN-19)
Proof: run browser | tests/test_mobile_ui.py::test_guided_completion_responsive_and_local PASSED

**C20** - Uploaded and generated file bytes are sent only to same-origin application routes (JRN-20)
Proof: run browser | tests/test_tool_chaining.py::test_dedicated_file_handoff_is_same_origin PASSED

## Handoff

**Settled mid-build:** none
**Dispatched:** `/root/guided_tool_journey_review` at spec/design review, returned with 2 Blockers and 2 Majors; all four findings fixed in `design.md` and resolved in `review.md`.
**Walked:** T1-T6 implemented; T2 gate passed 165 tests, T3/T5 browser gate passed 177 tests, T4 mobile gate passed 19 tests, the T6 full journey passed, and the full repository suite passed with 16 platform-dependent skips.
**Blocked:** none
**Tried:** spec and design validation, independent cold review, code/test-contract research, T1-T5 browser tests, 165-test T2 gate, 175-test T3 gate, 19-test T4 gate, full suite, Ruff lint, changed-file formatting check, desktop and 360 px layout review
**Need:** run feature proofs, independent verifier, and final verification validator; then open a draft PR
