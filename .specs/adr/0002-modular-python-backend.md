# ADR 0002: Modular Python backend

- Status: accepted
- Date: 2026-12-24

## Context

The web entry point and worker accumulated routing, validation, storage and
conversion selection. Changes to one operation were difficult to review and
optional dependencies needed to remain isolated by capability profile.

## Decision

Keep one codebase and the existing web and worker processes. Compose the web
app in `main.py`, register routes in `api/`, validate uploads at the HTTP
boundary, and dispatch conversions from `conversion_dispatch.py`. Keep job
state in SQLite and shared record shapes in `job_types.py`. Format modules
remain independent of HTTP and worker lifecycle code. Use direct functions
and concrete types as needed.

## Consequences

Existing routes, job states, file storage and capability profiles remain the
compatibility contracts. Changes to operations require corresponding validation,
dispatch and tests. CI checks formatting, static types and the test suite.
