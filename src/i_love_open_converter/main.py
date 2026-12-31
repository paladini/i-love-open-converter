from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from . import http_runtime as runtime
from .api.jobs import register_jobs
from .api.pages import register_pages
from .api.previews import register_previews
from .capabilities import CapabilityManifest, CapabilityManifestError
from .config import Settings, get_settings
from .database import initialize, publish_operation_policy
from .feature_runtime import load_feature_symbols
from .gateway_scheme import GatewaySchemeMiddleware
from .http_runtime import (
    BASE_DIR,
    DEFAULT_CAPABILITY_MANIFEST,
)
from .http_runtime import SUPPORTED_OPERATIONS as SUPPORTED_OPERATIONS
from .secret_broker import CredentialBroker, credential_socket_path, remove_legacy_password_sidecars


def create_app(
    settings: Settings | None = None,
    capability_manifest: CapabilityManifest | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    manifest = (capability_manifest or DEFAULT_CAPABILITY_MANIFEST).restrict_operations(
        settings.allowed_operations
    )
    enabled_operations = manifest.implemented_operation_ids
    raw_operation = manifest.operation("image.from_raw")
    raw_extensions = frozenset(raw_operation.input_extensions) if raw_operation else frozenset()
    raw_input_limit = (
        raw_operation.max_input_bytes
        if raw_operation and raw_operation.max_input_bytes
        else settings.max_file_size_bytes
    )
    if raw_operation and raw_operation.max_input_bytes:
        raw_input_limit = min(raw_input_limit, runtime.MAX_RAW_INPUT_BYTES)
    office_families = manifest.office_families
    signature_report_operations = frozenset(
        operation.id
        for operation in manifest.operations.values()
        if operation.pack == "pdf-signatures" and operation.status == "implemented"
    )
    credential_broker = CredentialBroker(credential_socket_path(settings.data_dir))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        load_feature_symbols(manifest.module_ids, runtime.__dict__, package="i_love_open_converter")
        settings.prepare()
        remove_legacy_password_sidecars(settings.jobs_dir)
        initialize(settings.database_path)
        publish_operation_policy(settings.database_path, enabled_operations)
        credential_broker.start()
        try:
            yield
        finally:
            credential_broker.close()

    app = FastAPI(title="I Love Open Converter", docs_url=None, redoc_url=None, lifespan=lifespan)
    if os.environ.get("ILOC_TRUST_GATEWAY") == "1":
        app.add_middleware(GatewaySchemeMiddleware)
    app.state.settings = settings
    app.state.enabled_operations = ",".join(sorted(enabled_operations))
    app.state.capability_manifest = manifest
    app.state.credential_broker = credential_broker
    app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail
        if isinstance(detail, dict):
            payload = detail
        else:
            payload = {"error": {"code": "request_failed", "message": str(detail)}}
        return JSONResponse(status_code=exc.status_code, content=payload, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        del exc
        return JSONResponse(
            status_code=422,
            content={
                "error": {"code": "invalid_options", "message": "Verifique os campos enviados."}
            },
        )

    register_pages(app, settings, manifest, enabled_operations)
    register_previews(app, settings, raw_input_limit, raw_extensions)
    register_jobs(
        app,
        settings,
        raw_input_limit,
        raw_extensions,
        enabled_operations,
        office_families,
        signature_report_operations,
        credential_broker,
    )

    def is_manifest_route(path: str) -> bool:
        return path.startswith(("/tools/", "/api/scan/", "/api/pdf/")) or path in {
            "/api/jobs/{job_id}/signature-report",
            "/api/jobs/{job_id}/preview",
        }

    registered_manifest_paths = {
        path
        for route in app.router.routes
        if (path := getattr(route, "path", "")) and is_manifest_route(path)
    }
    declared_manifest_paths = {route.path for route in manifest.routes}
    if registered_manifest_paths != declared_manifest_paths:
        missing = registered_manifest_paths - declared_manifest_paths
        unknown = declared_manifest_paths - registered_manifest_paths
        raise CapabilityManifestError(
            "Capability route contract does not match the application routes; "
            f"missing descriptors={sorted(missing)}, unknown routes={sorted(unknown)}."
        )
    active_manifest_paths = manifest.route_paths
    app.router.routes = [
        route
        for route in app.router.routes
        if not is_manifest_route(getattr(route, "path", ""))
        or getattr(route, "path", "") in active_manifest_paths
    ]

    return app


app = create_app()


def __getattr__(name: str) -> object:
    return getattr(runtime, name)
