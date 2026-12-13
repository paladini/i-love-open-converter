# LESSONS - auto-maintained by scripts/lessons.py

> Machine-owned. Do NOT hand-edit. Changes are overwritten on the next `lessons.py` write.
> Canonical state lives in `.specs/lessons.json`. Edit lessons only via the script.
> promote_threshold=2 distinct features · window_days=45 · quarantine_threshold=2

## Confirmed (load these at Plan/Checks)

Corroborated across multiple features. Safe to apply as guidance.

_none_

## Candidates (under observation - do NOT load as guidance yet)

Seen once or not yet corroborated. Tracked, not trusted.

### L-001 - Check every in-scope route against shared UI selectors, including routes with distinct result-link IDs.
- signal: `plan_gap` · recurrence: 1 feature(s) · scope: `frontend` · harmful: 0
- features: guided-tool-journey
- evidence: src/i_love_open_converter/templates/office-to-pdf.html:6 (frontend)
- last seen: 2026-12-13T13:17:20Z

### L-002 - Describe a test harness from the fixture that actually starts it, not from the framework named in the test.
- signal: `plan_gap` · recurrence: 1 feature(s) · scope: `tests` · harmful: 0
- features: guided-tool-journey
- evidence: tests/test_mobile_ui.py:29 (tests)
- last seen: 2026-12-13T13:17:21Z

## Quarantined (failed when applied - ignore)

A confirmed lesson that recurred alongside failure. Kept for the maintainer to review.

_none_
