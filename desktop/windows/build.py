"""Build a fresh developer bundle. No download or installation at launch."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
# Python.org Windows embeddable package (64-bit), 3.14.11
RUNTIME_SHA256 = "52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964"


def run(*args):
    subprocess.run(args, cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("runtime", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    if os.name != "nt" or sys.version_info[:2] != (3, 14) or sys.maxsize <= 2**32:
        parser.error("Build on Windows x64 with CPython 3.14.")
    output = args.output.resolve()
    with args.runtime.open("rb") as runtime:
        if hashlib.file_digest(runtime, "sha256").hexdigest() != RUNTIME_SHA256:
            parser.error("Unexpected Python runtime SHA-256.")
        output.mkdir()
        with ZipFile(runtime) as archive:
            archive.extractall(output)
    (output / "python314._pth").write_text("python314.zip\n.\npackages\n", encoding="ascii")
    requirements = output / "requirements.txt"
    run(
        "uv",
        "export",
        "--locked",
        "--no-default-groups",
        "--group",
        "image-raster",
        "--no-emit-project",
        "--output-file",
        requirements,
        "--quiet",
    )
    run(
        "uv",
        "pip",
        "install",
        "--python",
        output / "python.exe",
        "--only-binary",
        ":all:",
        "--target",
        output / "packages",
        "--require-hashes",
        "-r",
        requirements,
    )
    package = "i_love_open_converter"
    profile = output / "selection.json"
    # Never include local caches or developer files in the filtered package.
    with TemporaryDirectory() as staging:
        source = Path(staging) / "src" / package
        files = subprocess.check_output(["git", "ls-files", "-z", "--", f"src/{package}"], cwd=ROOT)
        for name in files.decode("utf-8").split("\0"):
            if name:
                target = Path(staging) / name
                target.parent.mkdir(exist_ok=True, parents=True)
                shutil.copyfile(ROOT / name, target)
        run(
            sys.executable,
            ROOT / "scripts/feature_profiles.py",
            "prepare",
            "--profile",
            "custom",
            "--packs",
            "image-raster",
            "--source-root",
            source,
            "--output-root",
            output / package,
            "--selection-output",
            profile,
        )
    plan = json.loads(profile.read_text(encoding="utf-8"))
    if plan["models"] or plan["executables"] or plan["python_groups"] != ["image-raster"]:
        raise RuntimeError("Profile changed. Review dependencies before packaging.")
    shutil.copyfile(ROOT / "LICENSE", output / "LICENSE")
    shutil.copyfile(HERE / "launch.py", output / "launch.py")
    digests = {
        path.relative_to(output).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(output.rglob("*"))
        if path.is_file()
    }
    (output / "assets.json").write_text(json.dumps(digests, indent=2), encoding="utf-8")
    run(output / "python.exe", "-IB", output / "launch.py", "--verify")


if __name__ == "__main__":
    main()
