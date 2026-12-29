# Project Structure

## Python modules

| Module | Responsibility |
| --- | --- |
| `main.py` | FastAPI composition, lifecycle and capability route filtering |
| `api/pages.py`, `api/previews.py`, `api/jobs.py` | HTTP endpoints |
| `api/upload_options.py`, `api/uploads.py` | Validate uploads, store files and enqueue jobs |
| `http_runtime.py` | Shared HTTP helpers and optional feature loading |
| `database.py`, `job_types.py` | SQLite persistence and shared job records |
| `worker.py`, `conversion_dispatch.py` | Job lifecycle and converter selection |
| `*_ops.py`, `*_worker.py` | Format operations and isolated subprocess entry points |

**Root:** `d:\code\i-love-open-converter`

## Directory Tree

```text
i-love-open-converter/
├── .github/workflows/       # CI (ruff, pytest, container builds) & image publishing
├── .specs/                  # Architecture decisions, codebase docs, and feature specs
│   ├── adr/
│   ├── codebase/
│   ├── features/
│   └── project/
├── docker/                  # Container entrypoints & runtime configuration
├── docs/                    # Product screenshots and social preview assets
├── scripts/                 # CI coverage skip verification & container publishing
├── src/i_love_open_converter/
│   ├── static/
│   │   ├── css/app.css      # Unified OKLCH design system & Studio layout
│   │   ├── fonts/           # Bundled DejaVu TTF fonts
│   │   └── js/              # Home Studio controller (app.js) + 18 tool scripts
│   ├── templates/           # Home catalog/Studio (index.html) + 18 tool templates
│   ├── main.py              # FastAPI routes, upload limits, preview endpoints
│   ├── worker.py            # Background job processor
│   └── *_ops.py / *_worker.py # Domain conversion & sandboxed workers
└── tests/                   # API, format matrix, coverage, and Playwright UI tests
```
