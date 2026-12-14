# Guided Tool Journey verification

**Verdict**: PASS
**Proofs**: `proofs.md` at `6dc50a6`
**Verifier**: independent sub-agents (author != verifiers; full review and corrective rechecks)

## Checks

| Check | Test | Holds |
| --- | --- | --- |
| C1 | `tests/test_mobile_ui.py::test_home_shows_neutral_chooser_and_starter_actions` | yes |
| C2 | `tests/test_mobile_ui.py::test_home_shows_neutral_chooser_and_starter_actions` | yes |
| C3 | `tests/test_mobile_ui.py::test_home_shows_neutral_chooser_and_starter_actions` | yes |
| C4 | `tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results` | yes |
| C5 | `tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results` | yes |
| C6 | `tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results` | yes |
| C7 | `tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results` | yes |
| C8 | `tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results` | yes |
| C9 | `tests/test_mobile_ui.py::test_catalog_search_matches_bilingual_aliases_and_recovers_from_empty_results` | yes |
| C10 | `tests/test_mobile_ui.py::test_full_guided_tool_journey` | yes |
| C11 | `tests/test_mobile_ui.py::test_dedicated_tool_queued_processing_and_failure_states` | yes |
| C12 | `tests/test_mobile_ui.py::test_dedicated_tool_completion_and_retry` | yes |
| C13 | `tests/test_mobile_ui.py::test_full_guided_tool_journey` | yes |
| C14 | `tests/test_tool_chaining.py::test_compatible_output_matrix_covers_supported_outputs` | yes |
| C15 | `tests/test_tool_chaining.py::test_continue_with_another_tool_chaining` | yes |
| C16 | `tests/test_tool_chaining.py::test_handoff_is_single_use_and_expires` | yes |
| C17 | `tests/test_tool_chaining.py::test_handoff_fallback_keeps_manual_actions` | yes |
| C18 | `tests/test_mobile_ui.py::test_guided_completion_responsive_and_local` | yes |
| C19 | `tests/test_mobile_ui.py::test_guided_completion_responsive_and_local` | yes |
| C20 | `tests/test_tool_chaining.py::test_dedicated_file_handoff_is_same_origin` | yes |

## Findings

| Finding | Evidence | Fix | Closed |
| --- | --- | --- | --- |
| Recognized-query selection could show the wrong theme or accepted formats (C3) | After `?tool=pdf.compress`, the browser test checks the PDF domain, `.pdf,application/pdf`, and the compression option | Assert query-selected theme, accepted format, and existing option | `b25241d` - added query assertions |
| Home completion could omit its start-another control (C10) | The integrated journey checks the home result name, download, and `#reset-button` text; it later checks `#choose-another-file` on the dedicated route | Assert start-another controls on home and dedicated results | `6dc50a6` - added home reset assertion |
| Queued and processing messages could lack accessible status semantics (C11) | The browser test checks `role="status"`, `aria-live="polite"`, and both job-state messages | Assert status-region semantics during queued and processing states | `b25241d` - added status assertions |
| A selected tool could submit the wrong operation identifier (C13) | The integrated journey accepts only the expected `pdf.compress` and `pdf.watermark` submissions, and checks the selected compression profile and accepted format | Assert submitted operation, selected option, and accepted format | `b25241d` - added operation contract to the journey |
| A handoff could expire early or survive past five minutes (C16) | The boundary test consumes at 299,999 ms and rejects at 300,000 ms; the implementation expires at `age >= MAX_AGE_MS` | Assert the just-before and exact-expiry boundaries | `b25241d` - fixed expiry comparison and added boundary checks |
