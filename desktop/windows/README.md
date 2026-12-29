# Windows desktop packaging experiment

Developer prototype for [#144](https://github.com/paladini/i-love-open-converter/issues/144). Use synthetic files and a disposable Windows x64 account. The [supported setup](../../README.md#quick-start-with-docker) still uses Docker. There is no publicly trusted desktop release.

The Start menu shortcut opens the local web app and a small console. Conversion, compression and resizing use the image-raster pack. No PDF tools, AI models, remote URL capture, app analytics, background service or updater are included. A first local build used 54.1 MB of uncompressed files including Python, wheels and web assets. This excludes the browser, installer, jobs, memory and disk allocation overhead. The test prints fresh measurements for each build.

## Build and test

Use a clean checkout on Windows x64 with Git, uv, CPython 3.14 and Inno Setup 6. Build tools need network access. The staged app contains the interpreter and dependencies and needs no package downloads at launch.

```powershell
uv sync --locked --group image-raster
uv run --no-sync playwright install chromium
$stage = Join-Path $env:TEMP ([guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $stage
Invoke-WebRequest https://www.python.org/ftp/python/3.14.11/python-3.14.11-embed-amd64.zip -OutFile "$stage\python.zip"
uv run --no-sync python desktop/windows/build.py "$stage\python.zip" "$stage\Local Bundle"
uv run --no-sync python desktop/windows/smoke.py "$stage\Local Bundle"
```

The builder checks the [Python 3.14.11 Windows embeddable x64 digest](https://www.python.org/downloads/release/python-31411/), installs hash-locked binary wheels and filters tracked source paths through the project's profile builder. The launcher checks bundled files against a local manifest. This catches accidental corruption. A local user who can replace the manifest, interpreter or launcher can also bypass that check.

The [Windows prototype workflow](../../.github/workflows/windows-prototype.yml) creates a one-hour, self-signed code signing certificate on a disposable runner. Inno Setup signs setup and uninstall with this non-exportable test key. The job removes the key before installation and checks both signer thumbprints. It installs per user, exercises the browser, tests a damaged template and checks that removal leaves a synthetic job marker. It publishes no artifacts and never adds a trusted root. Run it manually after changes to the app or dependency lock.

An initial CI build measured 19.3 MB for setup and 58.7 MB installed including the uninstaller. Windows reported `UnknownError` for trust on both test signatures. These checks cover signer integration only. They cannot establish signature trust, publisher identity or SmartScreen reputation.

Local compilation requires a separately configured [Inno Setup SignTool](https://jrsoftware.org/ishelp/topic_setup_signtool.htm) named `ILOC` for setup and uninstall. No production signer has been tested. Before distribution, verify publisher and timestamp for setup and uninstall, audit every executable and third-party notice, sign a release manifest, test clean-machine upgrades and rollback and complete [#141](https://github.com/paladini/i-love-open-converter/issues/141).

## Run, stop and remove

```powershell
& "$stage\Local Bundle\python.exe" -IB "$stage\Local Bundle\launch.py" --hours 1
```

- The launcher opens the default browser once. Keep the console open during conversion. Press Enter there to stop after jobs finish. Closing a tab leaves the server running. Restart the launcher to obtain another sign-in link. Treat the one-use link and any manual console output as private.
- The limits are five files, 20 MiB each, 50 MiB combined. Choose `--hours 1`, `--hours 4` or `--hours 24` when starting. The shortcut uses one hour. Running cleanup removes expired jobs. While stopped, files remain on disk. Use **Delete now** for earlier removal. Browser downloads are separate.
- Stop the app before uninstalling via Windows Settings. The installer leaves `%LOCALAPPDATA%\ILOC-Prototype\jobs-data` in place. Review and remove that exact folder separately to discard all stored jobs. For a staged build, also remove your own disposable staging folder. Updates are manual. Use a fresh build and uninstall the previous one first to avoid stale files. Back up any data you need before switching versions.

## Isolation and adoption decision

The server binds an exclusive, ephemeral IPv4 loopback socket and checks Host, Origin and a per-launch session. The one-use secret travels in a URL fragment and is exchanged for an HttpOnly, SameSite Strict cookie. Other services on the same loopback host can receive cookies across ports. Browser history, extensions, local processes and command-line inspection remain trust boundaries. Use a dedicated browser profile on a trusted machine. The Python socket audit hook and browser smoke test cover common outbound requests. Neither provides OS-level network isolation or controls native libraries. The app and worker share the current user's privileges and process. There is no container filesystem boundary, memory limit, sandbox or guarantee of secure erasure.

Keep Docker as the supported distribution until signed, isolated builds pass real first-run trials. A macOS pilot would need a signed and notarized app bundle, native dependency checks for each architecture and a separate user data directory. A Linux pilot could evaluate a sandboxed Flatpak with explicit file access and browser handoff. Neither alternative has been built or measured. Compare install size, peak memory, startup, upgrade, conversion and removal on clean hosts before adopting any of them.
