# Guided Tool Journey Specification

**Approved**: 2026-12-13 - user: "Está aprovado, só dale!" - hash: 581eea87aeee
**Scope**: Large

## Problem Statement

The home page explains the three-step flow but opens with `image.convert` selected and its upload controls visible before the visitor chooses a tool. Dedicated tool pages present different completion states, and local file handoff is currently wired to only some routes. The user asked to make the existing PDF and image tools easier to discover and use from start to finish, with the ease of iLovePDF and iLoveIMG, while retaining the product's self-hosted and local-first behavior.

## Goals

- [ ] Start from a clear tool choice without an unrelated operation selected.
- [ ] Find tools by name or familiar task wording in Portuguese and English and recover from an empty search.
- [ ] Give every downloadable operation a consistent success state and an obvious next action.
- [ ] Let compatible follow-up tools use the generated file without another upload.
- [ ] Keep home and dedicated tool flows usable at 360 px and 1280 px without horizontal page overflow.

## Out of Scope

| Feature | Reason |
| --- | --- |
| Conversion algorithms, job APIs, output formats, or upload limits | The request concerns discovery and interaction; current processing behavior stays intact. |
| New conversion tools or a custom workflow builder | This iteration improves the path through tools that already exist. |
| Cloud imports, third-party file transfer, analytics, or external UI assets | The project is self-hosted and local-first; the interface must keep that boundary. |
| Release, deployment, or publishing | The requested work is a local implementation. |

---

## Assumptions & Open Questions

| Assumption / decision | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Scope across the product | Cover the home page and all existing PDF and image tools, including dedicated tool routes | The user explicitly asked for the existing tools to become easier to use as a whole | y - user |
| Existing workspace design | Keep the two-column studio, full searchable catalog, domain colors, local processing, and current tool forms | Decision AD-024 and the completed experience redesign already establish this foundation | y - project state |
| Home page first-use state | Do not select `image.convert` automatically; show a chooser and four starter actions: Compress PDF, Merge PDF, PDF to Word, and Compress image | The default image operation conflicts with the instruction to choose a tool first; the four actions shorten the path without claiming measured popularity | delegated default |
| Tool search | Match current labels plus curated task aliases in both interface languages, entirely in the browser | No search service or analytics is needed | delegated default |
| Follow-up file transfer | Reuse IndexedDB, stage one compatible output at a time, allow one consumption within five minutes, and clear it after consumption or expiry | This matches the existing handoff lifetime and keeps file bytes in the browser until the next same-origin upload | y - current implementation |
| Reference products | Treat iLovePDF and iLoveIMG as non-binding usability inspiration; keep this product's name, colors, and local-first identity | The project decisions preserve its own brand | y - user and project state |

**Open questions:** none. The user delegated the full experience scope and asked to use the TLC spec-driven workflow.

---

## User Stories

### P1: Choose and start the right tool

**User Story**: As a self-hosted user, I want a clear starting point and task-based search so that I can find the right PDF or image tool without first seeing an unrelated upload form.

**Why P1**: The first screen currently selects an image operation before the visitor chooses a task.

**Acceptance Criteria**:

1. **JRN-01** WHEN the home page loads without a recognized `tool` query value THEN the system SHALL show a localized tool chooser with no active tool card and no image-only upload controls.
2. **JRN-02** WHEN the home page loads without a recognized `tool` query value THEN the system SHALL show the four starter actions named in the assumptions as direct ways to select those existing tools.
3. **JRN-03** WHEN a visitor selects a catalog card, starter action, or recognized `tool` query value THEN the system SHALL show that operation's existing title, domain theme, accepted files, and options in the studio workspace.
4. **JRN-04** WHEN a visitor enters a supported Portuguese or English task alias in catalog search THEN the system SHALL filter the catalog to matching existing tools without a page reload or network request. Examples include `diminuir tamanho` for PDF and image compression, `juntar PDF` for PDF merge, and `remove background` for background removal.
5. **JRN-05** IF search and category filters leave no available tool cards THEN the system SHALL show a localized empty-result message.
6. **JRN-06** WHEN a visitor activates the empty-result recovery control THEN the system SHALL clear the search and return the category filter to All.
7. **JRN-07** WHEN a visitor changes the selected category THEN the system SHALL expose the selected state on every category chip with `aria-pressed`.
8. **JRN-08** WHEN search or category filters change THEN the system SHALL announce the visible tool count through an `aria-live` region.
9. **JRN-09** WHEN a visitor operates search, filters, starter actions, or tool cards with a keyboard THEN the system SHALL keep each control reachable and show a visible focus state.

**Independent Test**: In Portuguese and English, choose a starter action, search by task aliases, recover from an empty result, and complete the interactions with a keyboard.

### P1: Complete any existing tool operation

**User Story**: As a self-hosted user, I want the upload, processing, error, and success states to read consistently so that I can tell what is happening and retrieve the output from any existing tool.

**Why P1**: The home workspace and dedicated routes currently use different result layouts and controls.

**Acceptance Criteria**:

1. **JRN-10** WHEN any existing operation that returns a downloadable file succeeds THEN the system SHALL show a localized completion state with the output filename when available, a primary download link, and a control to start another file.
2. **JRN-11** WHILE an operation is queued or processing THEN the system SHALL announce its current localized state in an accessible status region.
3. **JRN-12** IF an operation fails THEN the system SHALL keep its input available for retry or replacement and show a localized error in an accessible status region.
4. **JRN-13** WHEN a user opens a tool from a starter action or catalog card THEN the system SHALL preserve that operation's current form controls, option values, accepted formats, and backend operation identifier.

**Independent Test**: Exercise successful, processing, and failed jobs on the home workspace and representative dedicated PDF routes, then check the required controls and status announcements.

### P2: Continue with a compatible result

**User Story**: As a self-hosted user, I want to continue with a related tool using the file I just created so that I do not have to download and upload it between steps.

**Why P2**: The current browser handoff covers only a subset of dedicated tool routes.

**Acceptance Criteria**:

1. **JRN-14** WHEN a successful output format is accepted by another existing tool THEN the system SHALL show up to four compatible next-tool actions in the completion state.
2. **JRN-15** WHEN a visitor activates a compatible next-tool action THEN the system SHALL stage the successful output in IndexedDB and open the destination with that output selected in its matching file input.
3. **JRN-16** WHILE a staged handoff exists, the system SHALL allow one consumption within five minutes and remove the staged file after consumption or expiry.
4. **JRN-17** IF IndexedDB is unavailable or a handoff cannot be staged THEN the system SHALL keep the current download available and provide a manual upload path to the destination tool.

**Independent Test**: Complete a PDF operation and an image operation, continue through a compatible destination, and verify single-use, expiry, and the manual fallback.

### P2: Keep the journey responsive and local

**User Story**: As a visitor using a phone, keyboard, or assistive technology, I want the same tool journey to remain readable and operable without sending files to another service.

**Why P2**: The product serves self-hosted installations on varied screens and must retain its local-first promise.

**Acceptance Criteria**:

1. **JRN-18** WHEN the home page or a dedicated tool page is viewed at 360 px or 1280 px wide THEN the system SHALL keep document width equal to viewport width and make every primary action reachable.
2. **JRN-19** The system SHALL load interface fonts, scripts, and icons from the application origin.
3. **JRN-20** The system SHALL send uploaded or generated file bytes only to same-origin application routes.

**Independent Test**: Check home and dedicated-tool flows at both widths, inspect keyboard focus, and record browser requests during upload, processing, download, and continuation.

---

## Implicit Requirements

| Dimension | Lands on |
| --- | --- |
| Input validation & bounds | JRN-03, JRN-04, JRN-14 |
| Failure / partial-failure states | JRN-12, JRN-17 |
| Idempotency / retry / duplicate handling | JRN-15, JRN-16 |
| Auth boundaries & rate limits | N/A - self-hosted UI change with no authentication or API changes |
| Concurrency / ordering | JRN-15, JRN-16 - one pending output is replaced by a later explicit handoff and consumed once |
| Data lifecycle / expiry | JRN-16 |
| Observability | N/A - no telemetry; visible status and errors are covered by JRN-11 and JRN-12 |
| External-dependency failure | JRN-17, JRN-19, JRN-20 |
| State-transition integrity | JRN-10, JRN-11, JRN-12, JRN-15 |

## Sources

- User request (2026-12-12): “Agora executa isso e faz ir ficando melhor e tendo ferramentas ultra amigáveis, fáceis, bonitas e rápidas igual temos no I Love PDF e I Love IMG. Tudo de mais moderno e leve.” - sets the goal and broad scope.
- `.specs/STATE.md`, AD-006 and AD-024 - preserve local-first processing, the product identity, and the current studio foundation.
- `src/i_love_open_converter/templates/index.html` and `static/js/app.js` - current default operation, tool selection, search, and result flow.
- `static/js/tool-chaining.js` and `static/js/pdf-tool.js` - current local handoff implementation and route coverage.
- [iLovePDF](https://www.ilovepdf.com/) and [iLoveIMG](https://www.iloveimg.com/) - non-binding usability inspiration, per the user's comparison.

## Success Criteria

- [ ] A Playwright browser test exercises the home chooser, bilingual alias search, empty-result recovery, completion state, compatible handoff, fallback, and responsive layouts.
- [ ] The existing form inventory and conversion operation contracts pass unchanged.
- [ ] `uv run ruff check .` and the project's full command `uv run pytest -q -rs` pass after implementation.
- [ ] No third-party UI assets or file-transfer destinations are added.
