# Repository Agent Instructions

## Python backend

- Keep the backend a modular monolith. `main.py` wires the app; `api/` owns HTTP routes, upload validation and storage. `api/jobs.py` exposes jobs and `database.py` persists them. `worker.py` owns the job lifecycle; `conversion_dispatch.py` selects converters. Format modules own conversion logic and must not import `api/`, `main.py`, or `worker.py`.
- Prefer direct functions and concrete types. Keep shared job and artifact shapes in `job_types.py`; validate operation options at the HTTP boundary. Avoid new layers without a current caller.
- For an operation change, update supported operations, upload validation and dispatch as needed. Add operation-level and job flow tests, including rejection and isolation behavior where relevant. See `.specs/codebase/` and ADR 0002.
- Run `uv sync --all-groups --locked`, `uv run ruff check .`, `uv run ruff format --check src tests`, `uv run ty check src tests`, and `uv run pytest -q -rs`.

## Release & Container Publishing Policy

Every new version release **must** be published to **both GitHub (GitHub Release + GHCR) and Docker Hub** (`docker.io/paladini/i-love-open-converter`) with multi-architecture (`linux/amd64` and `linux/arm64`) manifests for all canonical profiles:
- `full`: `<version>`, `<major>.<minor>`, `latest`, `<version>-full`, `<major>.<minor>-full`, and `full`.
- `essentials` (from 1.9.0): `<version>-essentials`, `<major>.<minor>-essentials`, and `essentials`.
- `images`: `<version>-images`, `<major>.<minor>-images`, and `images`.
- `pdf`: `<version>-pdf`, `<major>.<minor>-pdf`, and `pdf`.

Unqualified version and moving tags remain compatibility aliases for `full`.

### Required Release Checklist

1. **Version & lockfile:**
   - Bump `version` in `pyproject.toml`.
   - Set `IMAGE_TAG=<version>-essentials` in `.env.essentials` for the release. Keep the bare version in `.env.example` and the Compose fallback.
   - Run `uv lock` so `uv.lock` matches `pyproject.toml` (CI runs `uv sync --all-groups --locked`).
   - Move `## [Unreleased]` entries to `## [<version>] - YYYY-MM-DD` in `CHANGELOG.md`.
2. **Local verification:**
   - `uv sync --all-groups --locked`
   - `uv run ruff check .`
   - `uv run pytest -q -rs`
3. **GitHub Release & Container Publishing:**
   - Commit and push to `main`.
   - Create and push tag `v<version>` (`git tag v<version> && git push origin v<version>`).
   - Wait for `.github/workflows/publish-image.yml` to build and validate all eight profile/architecture pairs and publish versioned profile tags to GHCR. It also publishes to Docker Hub when the repository secrets are configured.
   - Verify both registries before creating the GitHub Release for `v<version>` (`gh release create v<version> ...`).
4. **Docker Hub (`paladini/i-love-open-converter`) & GHCR (`ghcr.io/paladini/i-love-open-converter`):**
   - Verify that both registries received every profile tag listed above as a multi-architecture manifest, and that the unqualified version, minor, and `latest` aliases point to `full`.
   - If the workflow reports Docker Hub promotion as pending because `DOCKERHUB_USERNAME` / `DOCKERHUB_TOKEN` are not configured, run `.\scripts\publish-container.ps1 -Version <version>` after `docker login`. The script copies already validated GHCR manifests and verifies each Docker Hub alias.
