"""Install the Debian runtime packages selected by a resolved image profile."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

PACKAGE_NAME = re.compile(r"^[a-z0-9][a-z0-9+.-]*$")


def main(selection_path: Path) -> None:
    selection = json.loads(selection_path.read_text(encoding="utf-8"))
    packages = sorted(set(selection.get("apt_packages", [])))
    if any(not PACKAGE_NAME.fullmatch(package) for package in packages):
        raise SystemExit("The selected profile contains an invalid Debian package name.")
    subprocess.run(["apt-get", "update"], check=True)
    subprocess.run(["apt-get", "upgrade", "-y", "--no-install-recommends"], check=True)
    if packages:
        subprocess.run(
            ["apt-get", "install", "-y", "--no-install-recommends", *packages], check=True
        )
    subprocess.run(["apt-get", "clean"], check=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: install_profile_packages.py PROFILE_SELECTION.json")
    main(Path(sys.argv[1]))
