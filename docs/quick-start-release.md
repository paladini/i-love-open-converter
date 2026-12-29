# Quick-start release package

Build from a local clone with Python 3.11 or newer, Git and the exact release
tag. The builder uses only the standard library. Run it after tagging the
release, before attaching assets to GitHub.

```sh
git fetch origin tag v1.9.0
python scripts/build_quick_start.py 1.9.0 ../release-assets
python scripts/build_quick_start.py 1.9.0 ../release-assets --verify
```

The first command after fetching creates the destination directory as needed
and refuses to overwrite an existing ZIP. Both Python commands print a SHA-256
line suitable for inclusion in the release's `SHA256SUMS`. Keep the exact ZIP
filename and two spaces between digest and filename.

The [builder](../scripts/build_quick_start.py) reads a fixed list of tagged
Git blobs. The user's working copy, `.env`, job data, caches and untracked
files are never added. It checks the project version, dated changelog section,
image defaults, local binding, port and retention. Each ZIP includes the
Windows and Unix launchers, Compose file, both configuration templates,
license, security notes and a [bilingual guide](../scripts/quick-start-guide.txt).
The first package, v1.9.0, predates the builder and uses the committed guide
by its immutable Git blob ID. Later releases read that guide from their own tag.

The release date fixes every timestamp at midnight. File order, modes and
Windows batch line endings are fixed. Identical compressor builds should
produce identical bytes. Different deflate implementations such as zlib and
zlib-ng can produce different ZIP digests for the same contents. Verify the
published ZIP's digest against the published checksums, then run `--verify`
against that file to check each entry's name, bytes, timestamp and mode.
Checksums alone do not establish publisher identity.

## Verify a published release

From the Actions tab, run [Verify quick-start release](../.github/workflows/verify-quick-start.yml)
on main with a version such as `1.9.0`. The workflow requires an existing
release, its ZIP and `SHA256SUMS`, and a public multi-architecture Essentials
image. It has read-only repository access. It never publishes or uploads files.

Each fresh Linux runner (amd64 and arm64) checks the downloaded package,
builds twice, compares the builds, and extracts the verified download into a
folder with spaces. The job starts the included launcher, checks the loopback
port, image architecture and worker network settings, then converts a
synthetic PNG to JPEG. The job summary reports time to the first JPEG
including image download. It stops both services, restarts with image pulling
disabled, converts again and removes the containers. The settings, database
and a synthetic data marker must remain.

This covers automated Linux checks for [#141](https://github.com/paladini/i-love-open-converter/issues/141).
It does not simulate loss of all network connectivity, assess accessibility,
or replace clean-host user trials, upgrades or rollbacks on supported systems.
