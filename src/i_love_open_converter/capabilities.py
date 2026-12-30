"""Load and validate the immutable first-party capability contract."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

from .feature_runtime import registered_module_ids

SCHEMA_VERSION = 2
OPERATION_ID = re.compile(r"^[a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+$")
HANDLER_IDS = frozenset({"image", "office", "pdf"})
MODULE_IDS = registered_module_ids()
OPERATION_STATUSES = frozenset({"implemented", "coming_soon", "omitted"})
SUPPORTED_ARCHITECTURES = frozenset({"linux/amd64", "linux/arm64"})


class CapabilityManifestError(ValueError):
    """The packaged capability contract is invalid or incompatible."""


@dataclass(frozen=True, slots=True)
class OperationCapability:
    id: str
    product: str
    pack: str
    name: Mapping[str, str]
    status: str
    handler: str | None
    modules: tuple[str, ...]
    template: str | None
    assets: tuple[str, ...]
    input_extensions: tuple[str, ...]
    max_input_bytes: int | None


@dataclass(frozen=True, slots=True)
class CapabilityPack:
    id: str
    product: str
    python_packages: tuple[str, ...]
    system_packages: tuple[str, ...]
    apt_packages: tuple[str, ...]
    executables: tuple[str, ...]
    models: tuple[str, ...]
    assets: tuple[str, ...]
    requires: tuple[str, ...]
    architectures: tuple[str, ...]
    worker_network: str
    included: bool


@dataclass(frozen=True, slots=True)
class CapabilityRoute:
    path: str
    operations: tuple[str, ...]
    requires_module: str | None = None


@dataclass(frozen=True, slots=True)
class CapabilityManifest:
    profile: str
    schema_version: int
    selected_packs: tuple[str, ...]
    core_runtime: CapabilityPack
    packs: Mapping[str, CapabilityPack]
    operations: Mapping[str, OperationCapability]
    routes: tuple[CapabilityRoute, ...]
    catalog_placeholders: tuple[Mapping[str, Any], ...]
    shared_assets: tuple[str, ...]

    def restrict_operations(self, allowlist: str) -> CapabilityManifest:
        """Narrow this installed profile without enabling omitted operations."""
        if not allowlist:
            return self
        requested = [item.strip() for item in allowlist.split(",")]
        if not all(requested) or len(set(requested)) != len(requested):
            raise CapabilityManifestError("ALLOWED_OPERATIONS contains empty or duplicate IDs.")
        unknown = set(requested) - self.operations.keys()
        if unknown & {"image.blur_faces", "image.blur_plates"}:
            raise CapabilityManifestError(
                "ALLOWED_OPERATIONS contains removed automatic detection IDs: "
                + ", ".join(sorted(unknown & {"image.blur_faces", "image.blur_plates"}))
                + ". Remove them before upgrading. Use image.blur_regions for manual blur."
            )
        if unknown:
            raise CapabilityManifestError(
                f"Unknown ALLOWED_OPERATIONS IDs: {', '.join(sorted(unknown))}."
            )
        enabled = self.implemented_operation_ids.intersection(requested)
        if not enabled:
            raise CapabilityManifestError("ALLOWED_OPERATIONS enables no installed operation.")
        return replace(
            self,
            operations=MappingProxyType({key: self.operations[key] for key in sorted(enabled)}),
            catalog_placeholders=(),
        )

    @property
    def included_pack_ids(self) -> frozenset[str]:
        return frozenset(pack_id for pack_id, pack in self.packs.items() if pack.included)

    @property
    def implemented_operation_ids(self) -> frozenset[str]:
        return frozenset(
            operation_id
            for operation_id, operation in self.operations.items()
            if operation.status == "implemented"
            and operation.pack in self.selected_packs
            and self.packs[operation.pack].included
        )

    @property
    def module_ids(self) -> frozenset[str]:
        return frozenset(
            module_id
            for operation in self.operations.values()
            if operation.status == "implemented"
            for module_id in operation.modules
        )

    @property
    def route_paths(self) -> frozenset[str]:
        implemented = self.implemented_operation_ids
        return frozenset(
            route.path
            for route in self.routes
            if any(
                operation_id in implemented
                and (
                    route.requires_module is None
                    or route.requires_module in self.operations[operation_id].modules
                )
                for operation_id in route.operations
            )
        )

    @property
    def office_families(self) -> Mapping[str, frozenset[str]]:
        return MappingProxyType(
            {
                operation_id: frozenset(operation.input_extensions)
                for operation_id, operation in self.operations.items()
                if operation.status == "implemented"
                and operation.handler == "office"
                and operation.input_extensions
            }
        )

    def operation(self, operation_id: str) -> OperationCapability | None:
        return self.operations.get(operation_id)

    def worker_handler(self, operation_id: str) -> str | None:
        operation = self.operation(operation_id)
        if operation is None or operation.status != "implemented":
            return None
        return operation.handler


def _mapping(value: Any, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise CapabilityManifestError(f"capability manifest {label} must be an object")
    return value


def _string(value: Any, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CapabilityManifestError(f"capability manifest {label} must be a non-empty string")
    return value


def _string_list(value: Any, label: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(not isinstance(item, str) or not item for item in value):
        raise CapabilityManifestError(f"capability manifest {label} must be a list of strings")
    if len(value) != len(set(value)):
        raise CapabilityManifestError(f"capability manifest {label} contains duplicates")
    return tuple(value)


def _safe_asset(value: Any, label: str) -> str:
    asset = _string(value, label)
    parts = Path(asset).parts
    if Path(asset).is_absolute() or ".." in parts or asset.startswith(("/", "\\")):
        raise CapabilityManifestError(
            f"capability manifest {label} must be a package-relative path"
        )
    return asset


def _freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return MappingProxyType({key: _freeze(item) for key, item in value.items()})
    if isinstance(value, list):
        return tuple(_freeze(item) for item in value)
    return value


def _validate_pack_dependency_graph(packs: Mapping[str, CapabilityPack]) -> None:
    visiting: list[str] = []
    visited: set[str] = set()

    def visit(pack_id: str) -> None:
        if pack_id in visiting:
            cycle = " -> ".join((*visiting, pack_id))
            raise CapabilityManifestError(f"Capability pack dependency cycle: {cycle}.")
        if pack_id in visited:
            return
        visiting.append(pack_id)
        for dependency in packs[pack_id].requires:
            if dependency not in packs:
                raise CapabilityManifestError(
                    f"Capability pack {pack_id!r} references unknown required pack {dependency!r}."
                )
            visit(dependency)
        visiting.pop()
        visited.add(pack_id)

    for pack_id in packs:
        visit(pack_id)


def load_capability_manifest(
    path: Path | None = None, *, asset_root: Path | None = None
) -> CapabilityManifest:
    """Load the installed contract; an optional path is only for controlled tests."""
    source = path or Path(__file__).with_name("capabilities.json")
    try:
        payload = json.loads(source.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise CapabilityManifestError(
            f"Capability manifest not found at {source}; "
            "rebuild the image with a packaged manifest."
        ) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise CapabilityManifestError(
            f"Could not read capability manifest at {source}: {exc}"
        ) from exc

    root = _mapping(payload, "root")
    version = root.get("schema_version")
    if type(version) is not int or version != SCHEMA_VERSION:
        raise CapabilityManifestError(
            f"Unsupported capability manifest schema_version {version!r}; "
            f"expected {SCHEMA_VERSION}."
        )
    profile = _string(root.get("profile"), "profile")

    raw_selected_packs = root.get("selected_packs")
    selected_packs = _string_list(raw_selected_packs, "selected_packs")
    if len(selected_packs) != len(set(selected_packs)):
        raise CapabilityManifestError("selected_packs cannot contain duplicate pack IDs.")

    raw_packs = root.get("packs")
    if not isinstance(raw_packs, list):
        raise CapabilityManifestError("capability manifest packs must be a list")
    packs: dict[str, CapabilityPack] = {}
    for raw_pack in raw_packs:
        pack = _mapping(raw_pack, "pack")
        pack_id = _string(pack.get("id"), "pack id")
        product = _string(pack.get("product"), f"pack {pack_id} product")
        if pack_id in packs:
            raise CapabilityManifestError(f"Duplicate capability pack id {pack_id!r}.")
        architectures = _string_list(pack.get("architectures"), f"pack {pack_id} architectures")
        if not architectures or set(architectures) - SUPPORTED_ARCHITECTURES:
            raise CapabilityManifestError(
                f"Capability pack {pack_id!r} has unsupported or empty architectures."
            )
        worker_network = _string(pack.get("worker_network"), f"pack {pack_id} worker_network")
        if worker_network not in {"none", "restricted"}:
            raise CapabilityManifestError(
                f"Capability pack {pack_id!r} has unsupported worker network policy."
            )
        included = pack.get("included")
        if type(included) is not bool:
            raise CapabilityManifestError(
                f"Capability pack {pack_id!r} needs a boolean included flag."
            )
        packs[pack_id] = CapabilityPack(
            id=pack_id,
            product=product,
            python_packages=_string_list(
                pack.get("python_packages"), f"pack {pack_id} python_packages"
            ),
            system_packages=_string_list(
                pack.get("system_packages"), f"pack {pack_id} system_packages"
            ),
            apt_packages=_string_list(pack.get("apt_packages"), f"pack {pack_id} apt_packages"),
            executables=_string_list(pack.get("executables"), f"pack {pack_id} executables"),
            models=_string_list(pack.get("models"), f"pack {pack_id} models"),
            assets=tuple(
                _safe_asset(value, f"pack {pack_id} asset")
                for value in _string_list(pack.get("assets"), f"pack {pack_id} assets")
            ),
            requires=_string_list(pack.get("requires"), f"pack {pack_id} requires"),
            architectures=architectures,
            worker_network=worker_network,
            included=included,
        )

    if set(selected_packs) - packs.keys():
        unknown = sorted(set(selected_packs) - packs.keys())
        raise CapabilityManifestError(
            f"selected_packs references unknown pack IDs: {', '.join(unknown)}."
        )
    if any(not packs[pack_id].included for pack_id in selected_packs):
        raise CapabilityManifestError("Every selected pack must be included in the image.")
    _validate_pack_dependency_graph(packs)
    for pack in packs.values():
        if pack.included and not all(packs[required].included for required in pack.requires):
            raise CapabilityManifestError(
                f"Capability pack {pack.id!r} is included without all required packs."
            )

    raw_core_runtime = _mapping(root.get("core_runtime"), "core_runtime")
    core_architectures = _string_list(
        raw_core_runtime.get("architectures"), "core_runtime architectures"
    )
    if not core_architectures or set(core_architectures) - SUPPORTED_ARCHITECTURES:
        raise CapabilityManifestError("Core runtime has unsupported or empty architectures.")
    core_worker_network = _string(raw_core_runtime.get("worker_network"), "core worker_network")
    if core_worker_network not in {"none", "restricted"}:
        raise CapabilityManifestError("Core runtime has unsupported worker network policy.")
    core_runtime = CapabilityPack(
        id="core-runtime",
        product="shared",
        python_packages=_string_list(
            raw_core_runtime.get("python_packages"), "core_runtime python_packages"
        ),
        system_packages=_string_list(
            raw_core_runtime.get("system_packages"), "core_runtime system_packages"
        ),
        apt_packages=_string_list(
            raw_core_runtime.get("apt_packages", []), "core_runtime apt_packages"
        ),
        executables=_string_list(raw_core_runtime.get("executables"), "core_runtime executables"),
        models=_string_list(raw_core_runtime.get("models"), "core_runtime models"),
        assets=tuple(
            _safe_asset(value, "core_runtime asset")
            for value in _string_list(raw_core_runtime.get("assets"), "core_runtime assets")
        ),
        requires=(),
        architectures=core_architectures,
        worker_network=core_worker_network,
        included=True,
    )

    raw_operations = root.get("operations")
    if not isinstance(raw_operations, list):
        raise CapabilityManifestError("capability manifest operations must be a list")
    operations: dict[str, OperationCapability] = {}
    for raw_operation in raw_operations:
        item = _mapping(raw_operation, "operation")
        operation_id = _string(item.get("id"), "operation id")
        if not OPERATION_ID.fullmatch(operation_id):
            raise CapabilityManifestError(f"Invalid operation id {operation_id!r}.")
        if operation_id in operations:
            raise CapabilityManifestError(f"Duplicate operation id {operation_id!r}.")
        product = _string(item.get("product"), f"operation {operation_id} product")
        pack = _string(item.get("pack"), f"operation {operation_id} pack")
        if pack not in packs:
            raise CapabilityManifestError(
                f"Operation {operation_id!r} references unknown pack {pack!r}."
            )
        if packs[pack].product != product:
            raise CapabilityManifestError(
                f"Operation {operation_id!r} product does not match pack {pack!r}."
            )
        status = _string(item.get("status"), f"operation {operation_id} status")
        if status not in OPERATION_STATUSES:
            raise CapabilityManifestError(
                f"Operation {operation_id!r} has unsupported status {status!r}."
            )
        handler_value = item.get("handler")
        if handler_value is None:
            handler = None
        else:
            handler = _string(handler_value, f"{operation_id} handler")
        modules = _string_list(item.get("modules", []), f"{operation_id} modules")
        raw_name = _mapping(item.get("name"), f"operation {operation_id} name")
        name = MappingProxyType(
            {
                locale: _string(raw_name.get(locale), f"operation {operation_id} name {locale}")
                for locale in ("en", "pt-BR")
            }
        )
        if status == "implemented":
            if pack not in selected_packs or not packs[pack].included:
                raise CapabilityManifestError(
                    f"Implemented operation {operation_id!r} belongs to an unselected pack."
                )
            if not all(packs[required].included for required in packs[pack].requires):
                raise CapabilityManifestError(
                    f"Implemented operation {operation_id!r} is missing a required pack."
                )
            if handler not in HANDLER_IDS:
                raise CapabilityManifestError(
                    f"Implemented operation {operation_id!r} has unknown handler {handler!r}."
                )
            if not modules:
                raise CapabilityManifestError(
                    f"Implemented operation {operation_id!r} has no runtime modules."
                )
        elif handler is not None or modules:
            raise CapabilityManifestError(
                f"Non-implemented operation {operation_id!r} cannot declare a runtime handler."
            )
        unknown_modules = set(modules) - MODULE_IDS
        if unknown_modules:
            raise CapabilityManifestError(
                f"Operation {operation_id!r} references unknown runtime modules: "
                f"{', '.join(sorted(unknown_modules))}."
            )

        template_value = item.get("template")
        template = (
            None
            if template_value is None
            else _safe_asset(template_value, f"{operation_id} template")
        )
        assets = tuple(
            _safe_asset(value, f"{operation_id} asset")
            for value in _string_list(item.get("assets", []), f"{operation_id} assets")
        )
        input_extensions = _string_list(
            item.get("input_extensions", []), f"{operation_id} input_extensions"
        )
        max_input_bytes = item.get("max_input_bytes")
        if max_input_bytes is not None and (
            type(max_input_bytes) is not int or max_input_bytes < 1
        ):
            raise CapabilityManifestError(
                f"Operation {operation_id!r} max_input_bytes must be a positive integer."
            )
        if handler == "office" and not input_extensions:
            raise CapabilityManifestError(
                f"Office operation {operation_id!r} needs explicit input extensions."
            )
        operations[operation_id] = OperationCapability(
            id=operation_id,
            product=product,
            pack=pack,
            name=name,
            status=status,
            handler=handler,
            modules=modules,
            template=template,
            assets=assets,
            input_extensions=input_extensions,
            max_input_bytes=max_input_bytes,
        )

    raw_routes = root.get("routes", [])
    if not isinstance(raw_routes, list):
        raise CapabilityManifestError("capability manifest routes must be a list")
    routes: list[CapabilityRoute] = []
    seen_paths: set[str] = set()
    for raw_route in raw_routes:
        route = _mapping(raw_route, "route")
        route_path = _string(route.get("path"), "route path")
        if not route_path.startswith("/") or ".." in Path(route_path).parts:
            raise CapabilityManifestError(f"Invalid capability route path {route_path!r}.")
        if route_path in seen_paths:
            raise CapabilityManifestError(f"Duplicate capability route path {route_path!r}.")
        seen_paths.add(route_path)
        route_operations = _string_list(route.get("operations"), f"route {route_path} operations")
        if not route_operations:
            raise CapabilityManifestError(f"Route {route_path!r} has no required operations.")
        unknown_operations = set(route_operations) - operations.keys()
        if unknown_operations:
            raise CapabilityManifestError(
                f"Route {route_path!r} references unknown operations: "
                f"{', '.join(sorted(unknown_operations))}."
            )
        required_module = route.get("requires_module")
        if required_module is not None and (
            not isinstance(required_module, str) or required_module not in MODULE_IDS
        ):
            raise CapabilityManifestError(f"Invalid required module for route {route_path!r}.")
        routes.append(CapabilityRoute(route_path, route_operations, required_module))

    raw_placeholders = root.get("catalog_placeholders", [])
    if not isinstance(raw_placeholders, list):
        raise CapabilityManifestError("capability manifest catalog_placeholders must be a list")
    placeholders: list[Mapping[str, Any]] = []
    for raw_placeholder in raw_placeholders:
        placeholder = _mapping(raw_placeholder, "catalog placeholder")
        placeholder_id = _string(placeholder.get("id"), "catalog placeholder id")
        if placeholder_id in operations:
            raise CapabilityManifestError(
                f"Catalog placeholder {placeholder_id!r} conflicts with an operation id."
            )
        if placeholder.get("status") != "coming_soon":
            raise CapabilityManifestError(
                f"Catalog placeholder {placeholder_id!r} must use status 'coming_soon'."
            )
        name = _mapping(placeholder.get("name"), f"catalog placeholder {placeholder_id} name")
        for locale in ("en", "pt-BR"):
            _string(name.get(locale), f"catalog placeholder {placeholder_id} name {locale}")
        _string(placeholder.get("product"), f"catalog placeholder {placeholder_id} product")
        _string(placeholder.get("category"), f"catalog placeholder {placeholder_id} category")
        related_operation = placeholder.get("related_operation")
        if related_operation is not None and related_operation not in operations:
            raise CapabilityManifestError(
                f"Catalog placeholder {placeholder_id!r} references an unknown operation."
            )
        if type(placeholder.get("order")) is not int:
            raise CapabilityManifestError(
                f"Catalog placeholder {placeholder_id!r} order must be an integer."
            )
        placeholders.append(_freeze(placeholder))

    shared_assets = tuple(
        _safe_asset(value, "shared asset")
        for value in _string_list(root.get("shared_assets", []), "shared_assets")
    )
    package_root = asset_root or source.parent
    for asset in core_runtime.assets:
        if not (package_root / "static" / asset).is_file():
            raise CapabilityManifestError(
                f"Core runtime references missing static asset {asset!r}."
            )
    for pack in packs.values():
        for asset in pack.assets if pack.included else ():
            if not (package_root / "static" / asset).is_file():
                raise CapabilityManifestError(
                    f"Capability pack {pack.id!r} references missing static asset {asset!r}."
                )
    for operation in operations.values():
        if (
            operation.template is not None
            and not (package_root / "templates" / operation.template).is_file()
        ):
            raise CapabilityManifestError(
                f"Operation {operation.id!r} references missing template {operation.template!r}."
            )
        for asset in operation.assets + shared_assets:
            if not (package_root / "static" / asset).is_file():
                raise CapabilityManifestError(
                    f"Operation {operation.id!r} references missing static asset {asset!r}."
                )

    return CapabilityManifest(
        profile=profile,
        schema_version=version,
        selected_packs=selected_packs,
        core_runtime=core_runtime,
        packs=MappingProxyType(packs),
        operations=MappingProxyType(operations),
        routes=tuple(routes),
        catalog_placeholders=tuple(placeholders),
        shared_assets=shared_assets,
    )
