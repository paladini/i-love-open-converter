"""Resolve safe, reproducible image profiles from the packaged capability manifest."""

from __future__ import annotations

import argparse
import copy
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST_PATH = ROOT / "src/i_love_open_converter/capabilities.json"
PYPROJECT_PATH = ROOT / "pyproject.toml"
SUPPORTED_PROFILES = frozenset({"full", "images", "pdf", "essentials", "custom"})
PROFILE_SHARED_PACKS = {"images": ("image-to-pdf",), "pdf": ("image-to-pdf",)}
# Conservative reviewed boundary. Other packs must be split and audited before
# opting them in. Dependency closure is checked, not only selected operations.
MODEL_FREE_REVIEWED_PACKS = frozenset(
    {"image-raster", "image-manual-privacy", "pdf-core", "document-runtime"}
)
MODEL_FREE_PYTHON_PACKAGES = frozenset(
    {
        "annotated-doc",
        "annotated-types",
        "anyio",
        "click",
        "fastapi",
        "h11",
        "idna",
        "jinja2",
        "markupsafe",
        "numpy",
        "opentelemetry-api",
        "pillow",
        "pydantic",
        "pydantic-core",
        "pymupdf",
        "pypdf",
        "python-multipart",
        "starlette",
        "typing-extensions",
        "typing-inspection",
        "uvicorn",
    }
)
MODEL_FREE_APT_PACKAGES = frozenset({"ca-certificates", "libc6"})
# Literal /static/ URLs put the quote before the prefix. Jinja's path argument puts it after '='.
STATIC_REFERENCE = re.compile(r"""(?:["']/static/|\bpath\s*=\s*["']/?)([^'"?#\s]+)""")


class ProfileError(ValueError):
    """The requested image profile is unsupported or incomplete."""


def _package_name(requirement: str) -> str:
    name = re.split(r"[<>=!~;]", requirement, maxsplit=1)[0]
    name = name.split("[", maxsplit=1)[0].strip()
    return re.sub(r"[-_.]+", "-", name).lower()


def validate_dependency_contract(manifest: dict[str, Any], pyproject: dict[str, Any]) -> None:
    project_packages = {_package_name(item) for item in pyproject["project"]["dependencies"]}
    core_packages = {_package_name(item) for item in manifest["core_runtime"]["python_packages"]}
    if project_packages != core_packages:
        raise ProfileError(
            "Core Python dependencies differ between pyproject.toml and capabilities.json: "
            f"project={sorted(project_packages)}, manifest={sorted(core_packages)}."
        )

    groups = pyproject.get("dependency-groups", {})
    for pack in manifest["packs"]:
        expected = {_package_name(item) for item in pack["python_packages"]}
        actual = {_package_name(item) for item in groups.get(pack["id"], [])}
        if expected != actual:
            raise ProfileError(
                f"Python dependency group {pack['id']!r} differs from its capability pack: "
                f"group={sorted(actual)}, manifest={sorted(expected)}."
            )

    runtime_groups = {group_id for group_id in groups if group_id != "dev" and groups[group_id]}
    package_groups = {pack["id"] for pack in manifest["packs"] if pack["python_packages"]}
    if runtime_groups != package_groups:
        raise ProfileError(
            "Dependency groups and capability packs differ: "
            f"groups={sorted(runtime_groups)}, packs={sorted(package_groups)}."
        )


def _dependency_closure(selected: set[str], packs_by_id: dict[str, dict[str, Any]]) -> set[str]:
    included: set[str] = set()
    visiting: list[str] = []

    def include(pack_id: str) -> None:
        if pack_id in visiting:
            cycle = " -> ".join((*visiting, pack_id))
            raise ProfileError(f"Capability pack dependency cycle: {cycle}.")
        if pack_id in included:
            return
        visiting.append(pack_id)
        for dependency in packs_by_id[pack_id]["requires"]:
            if dependency not in packs_by_id:
                raise ProfileError(
                    f"Capability pack {pack_id!r} requires unknown pack {dependency!r}."
                )
            if dependency in visiting:
                cycle = " -> ".join((*visiting, dependency))
                raise ProfileError(f"Capability pack dependency cycle: {cycle}.")
            include(dependency)
        visiting.pop()
        included.add(pack_id)

    for pack_id in sorted(selected):
        include(pack_id)
    return included


def validate_model_free_dependencies(manifest: dict[str, Any], included: set[str]) -> None:
    """Reject unreviewed lockfile dependencies and system packages for this policy."""
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    packages: dict[str, list[dict[str, Any]]] = {}
    for package in lock["package"]:
        packages.setdefault(_package_name(package["name"]), []).append(package)
    packs = [manifest["core_runtime"]] + [p for p in manifest["packs"] if p["id"] in included]
    apt = {name for pack in packs for name in pack["apt_packages"]}
    if unexpected_apt := apt - MODEL_FREE_APT_PACKAGES:
        raise ProfileError(
            f"Model-free build contains unreviewed system packages: {sorted(unexpected_apt)}."
        )
    if any("[" in req for pack in packs for req in pack["python_packages"]):
        raise ProfileError("Model-free build cannot select unreviewed package extras.")
    selected_groups = [pack["id"] for pack in packs if pack is not manifest["core_runtime"]]
    project_reqs = list(project["project"]["dependencies"])
    for group in selected_groups:
        project_reqs.extend(project.get("dependency-groups", {}).get(group, []))
    if any(not isinstance(req, str) or "[" in req for req in project_reqs):
        raise ProfileError("Model-free build cannot select unreviewed project dependency extras.")
    locked_project = [
        package
        for package in lock["package"]
        if package.get("source", {}).get("editable") == "."
        and package["name"] == project["project"]["name"]
    ]
    if len(locked_project) != 1:
        raise ProfileError("Model-free build requires one matching locked project.")
    locked_requirements = list(locked_project[0].get("dependencies", []))
    for group in selected_groups:
        locked_requirements.extend(locked_project[0].get("dev-dependencies", {}).get(group, []))
    if any(dep.get("extra") or dep.get("extras") for dep in locked_requirements):
        raise ProfileError("Model-free build cannot select unreviewed locked project extras.")
    manifest_roots = {_package_name(req) for pack in packs for req in pack["python_packages"]}
    if {_package_name(req) for req in project_reqs} != manifest_roots or {
        _package_name(dep["name"]) for dep in locked_requirements
    } != manifest_roots:
        raise ProfileError("Model-free project, lockfile and manifest dependencies differ.")
    pending = [_package_name(req) for pack in packs for req in pack["python_packages"]]
    seen: set[str] = set()
    while pending:
        name = pending.pop()
        if name in seen:
            continue
        if name not in MODEL_FREE_PYTHON_PACKAGES or name not in packages:
            raise ProfileError(f"Model-free build contains unreviewed Python dependency: {name}.")
        seen.add(name)
        # Follow every marker branch, making changes fail closed across platforms.
        for package in packages[name]:
            for dependency in package.get("dependencies", []):
                if dependency.get("extra") or dependency.get("extras"):
                    raise ProfileError("Model-free build contains unreviewed dependency extras.")
                pending.append(_package_name(dependency["name"]))


def _profile_operations(manifest: dict[str, Any], profile: str) -> list[dict[str, Any]]:
    operations = copy.deepcopy(manifest["operations"])
    if profile == "essentials":
        # The raster pack and document runtime can write photos without OpenCV.
        photo = next(op for op in operations if op["id"] == "image.to_pdf")
        photo["pack"] = "image-raster"
        photo["modules"] = [module for module in photo["modules"] if module != "scan"]
        photo["template"] = "index.html"
    return operations


def resolve_profile(
    manifest: dict[str, Any],
    profile: str,
    custom_packs: tuple[str, ...] = (),
    *,
    architecture: str | None = None,
    require_model_free: bool = False,
) -> dict[str, Any]:
    if profile not in SUPPORTED_PROFILES:
        raise ProfileError(
            f"Unsupported profile {profile!r}; choose full, images, pdf, essentials, or custom."
        )
    packs = manifest["packs"]
    packs_by_id = {pack["id"]: pack for pack in packs}
    operation_pack_ids = {operation["pack"] for operation in manifest["operations"]}
    if profile == "custom":
        if not custom_packs:
            raise ProfileError("The custom profile needs at least one --packs value.")
        if len(custom_packs) != len(set(custom_packs)):
            raise ProfileError("Custom pack names cannot be repeated.")
        if "image-privacy" in custom_packs:
            raise ProfileError(
                "The image-privacy pack was removed. Select image-manual-privacy "
                "for manual region blur; automatic face and plate detection are unavailable."
            )
        unknown = sorted(set(custom_packs) - packs_by_id.keys())
        if unknown:
            raise ProfileError(f"Unknown capability packs: {', '.join(unknown)}.")
        dependency_only = sorted(set(custom_packs) - operation_pack_ids)
        if dependency_only:
            raise ProfileError(
                "These packs are installed automatically as dependencies and cannot be "
                f"selected directly: {', '.join(dependency_only)}."
            )
        selected = set(custom_packs)
        # Existing custom pdf-core installations include OCR-assisted forms.
        if "pdf-core" in selected:
            selected.add("pdf-forms")
    elif custom_packs:
        raise ProfileError("--packs is only valid with the custom profile.")
    elif profile == "essentials":
        selected = {"image-raster", "image-manual-privacy", "pdf-core"}
    elif profile == "full":
        selected = set(packs_by_id)
    else:
        selected = {pack["id"] for pack in packs if pack["product"] == profile} | set(
            PROFILE_SHARED_PACKS[profile]
        )

    missing = sorted(selected - packs_by_id.keys())
    if missing:
        raise ProfileError(f"Profile {profile!r} references unknown packs: {', '.join(missing)}.")
    included = _dependency_closure(selected, packs_by_id)
    # Preserve OCR suggestions for existing custom pdf-core builds without exposing pdf.ocr.
    if profile == "custom" and "pdf-core" in custom_packs:
        included.update(_dependency_closure({"pdf-ocr"}, packs_by_id))

    if require_model_free:
        unreviewed = sorted(included - MODEL_FREE_REVIEWED_PACKS)
        if unreviewed:
            raise ProfileError(
                f"Model-free build contains unreviewed packs: {', '.join(unreviewed)}."
            )
        models = sorted(model for pack_id in included for model in packs_by_id[pack_id]["models"])
        if models or manifest["core_runtime"]["models"]:
            raise ProfileError("Model-free build includes declared model assets.")
        validate_model_free_dependencies(manifest, included)

    if architecture is not None:
        if architecture not in {"linux/amd64", "linux/arm64"}:
            raise ProfileError(f"Unsupported architecture {architecture!r}.")
        unsupported = sorted(
            pack_id
            for pack_id in included
            if architecture not in packs_by_id[pack_id]["architectures"]
        )
        if unsupported:
            raise ProfileError(
                f"Profile {profile!r} does not support {architecture}: {', '.join(unsupported)}."
            )

    active_operations = {
        operation["id"]
        for operation in _profile_operations(manifest, profile)
        if operation["status"] == "implemented" and operation["pack"] in selected
    }
    python_groups = sorted(
        pack_id for pack_id in included if packs_by_id[pack_id]["python_packages"]
    )
    apt_packages = sorted(
        set(manifest["core_runtime"]["apt_packages"])
        | {package for pack_id in included for package in packs_by_id[pack_id]["apt_packages"]}
    )
    model_ids = sorted({model for pack_id in included for model in packs_by_id[pack_id]["models"]})
    executables = sorted(
        {executable for pack_id in included for executable in packs_by_id[pack_id]["executables"]}
    )
    return {
        "profile": profile,
        "require_model_free": require_model_free,
        "selected_packs": sorted(selected),
        "included_packs": sorted(included),
        "operations": sorted(active_operations),
        "python_groups": python_groups,
        "apt_packages": apt_packages,
        "models": model_ids,
        "executables": executables,
        "architectures": sorted(
            set.intersection(*(set(packs_by_id[pack_id]["architectures"]) for pack_id in included))
        ),
    }


def profile_manifest(manifest: dict[str, Any], selection: dict[str, Any]) -> dict[str, Any]:
    selected = set(selection["selected_packs"])
    included = set(selection["included_packs"])
    products = {
        pack["product"]
        for pack in manifest["packs"]
        if pack["id"] in selected and pack["product"] in {"images", "pdf"}
    }
    result = copy.deepcopy(manifest)
    result["profile"] = selection["profile"]
    result["operations"] = _profile_operations(manifest, selection["profile"])
    result["selected_packs"] = selection["selected_packs"]
    for pack in result["packs"]:
        pack["included"] = pack["id"] in included
    for operation in result["operations"]:
        if "pdf-ocr" not in included:
            operation["modules"] = [module for module in operation["modules"] if module != "ocr"]
        if operation["id"] not in selection["operations"]:
            operation["status"] = "omitted"
            operation["handler"] = None
            operation["modules"] = []
            operation["template"] = None
            operation["assets"] = []
            operation["input_extensions"] = []
            operation["max_input_bytes"] = None
    result["catalog_placeholders"] = [
        placeholder
        for placeholder in result["catalog_placeholders"]
        if placeholder["product"] in products
    ]
    return result


def _template_assets(template_path: Path) -> set[str]:
    contents = template_path.read_text(encoding="utf-8")
    return {value.lstrip("/") for value in STATIC_REFERENCE.findall(contents)}


def prepare_build_context(
    source_root: Path,
    output_root: Path,
    manifest: dict[str, Any],
    selection: dict[str, Any],
) -> None:
    if output_root.exists():
        raise ProfileError(f"Output directory already exists: {output_root}")
    output_root.parent.mkdir(parents=True, exist_ok=True)
    built_manifest = profile_manifest(manifest, selection)
    active_ids = set(selection["operations"])
    active_operations = [
        operation for operation in built_manifest["operations"] if operation["id"] in active_ids
    ]
    templates = {"index.html"}
    static_assets = set(manifest["core_runtime"]["assets"])
    static_assets.update(manifest["shared_assets"])
    for pack in manifest["packs"]:
        if pack["id"] in selection["included_packs"]:
            static_assets.update(pack["assets"])
    for operation in active_operations:
        if operation["template"]:
            templates.add(operation["template"])
            if operation["template"] != "index.html":
                static_assets.update(
                    _template_assets(source_root / "templates" / operation["template"])
                )
        static_assets.update(operation["assets"])

    shutil.copytree(source_root, output_root)
    template_root = output_root / "templates"
    for path in template_root.iterdir():
        if path.is_file() and path.name not in templates:
            path.unlink()
    static_root = output_root / "static"
    for path in sorted(static_root.rglob("*"), reverse=True):
        if path.is_file() and path.relative_to(static_root).as_posix() not in static_assets:
            path.unlink()
        elif path.is_dir():
            try:
                path.rmdir()
            except OSError:
                pass

    (output_root / "capabilities.json").write_text(
        json.dumps(built_manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    selection["templates"] = sorted(templates)
    selection["static_assets"] = sorted(static_assets)


def load_inputs(manifest_path: Path = MANIFEST_PATH) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    pyproject = tomllib.loads(PYPROJECT_PATH.read_text(encoding="utf-8"))
    validate_dependency_contract(manifest, pyproject)
    return manifest, pyproject


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "prepare", "has-pack", "sync"):
        command = subparsers.add_parser(name)
        command.add_argument("--profile", choices=sorted(SUPPORTED_PROFILES), required=True)
        command.add_argument("--packs", default="", help="Comma-separated custom pack IDs.")
        command.add_argument("--architecture", choices=("linux/amd64", "linux/arm64"))
        command.add_argument("--require-model-free", action="store_true")
        command.add_argument("--manifest", type=Path, default=MANIFEST_PATH)
        if name == "has-pack":
            command.add_argument("pack_id")
        if name == "prepare":
            command.add_argument("--source-root", type=Path, required=True)
            command.add_argument("--output-root", type=Path, required=True)
            command.add_argument("--selection-output", type=Path, required=True)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        raw_pack_items = args.packs.split(",") if args.packs else []
        if any(not item.strip() for item in raw_pack_items):
            raise ProfileError("--packs cannot contain empty pack names.")
        custom_packs = tuple(item.strip() for item in raw_pack_items)
        manifest, _ = load_inputs(args.manifest)
        selection = resolve_profile(
            manifest,
            args.profile,
            custom_packs,
            architecture=args.architecture,
            require_model_free=args.require_model_free,
        )
        if args.command == "plan":
            print(json.dumps(selection, ensure_ascii=False, indent=2))
        elif args.command == "has-pack":
            if args.pack_id not in selection["included_packs"]:
                return 1
        elif args.command == "sync":
            command = [
                "uv",
                "sync",
                "--frozen",
                "--no-dev",
                "--no-default-groups",
            ]
            for group in selection["python_groups"]:
                command.extend(("--group", group))
            subprocess.run(command, cwd=ROOT, check=True)
        else:
            prepare_build_context(args.source_root, args.output_root, manifest, selection)
            args.selection_output.parent.mkdir(parents=True, exist_ok=True)
            args.selection_output.write_text(
                json.dumps(selection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            print(
                f"Prepared {args.profile} profile with "
                f"{len(selection['operations'])} operations and "
                f"{len(selection['included_packs'])} installed packs."
            )
    except (OSError, json.JSONDecodeError, ProfileError, subprocess.CalledProcessError) as exc:
        print(f"profile error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
