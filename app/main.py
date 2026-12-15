"""Dormant, read-only app factory; construction does not activate a server."""
from __future__ import annotations

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from .config import REPO_ROOT, Settings
from .content_contract import default_contract
from .routers.content import create_router, responses
from .services.content import ContentStore
from .services.contracts import ConfigurationError, ContentContract, NotFound, Unavailable

LOGGER = logging.getLogger(__name__)
HTTP_CONTRACT_VERSION = "2.0.0"

ERROR_BODY = {"type": "object", "additionalProperties": False, "required": ["detail"],
              "properties": {"detail": {"type": "string", "minLength": 1}}}
HEALTH_BODY = {"type": "object", "additionalProperties": False, "required": ["status"],
               "properties": {"status": {"const": "ok"}}}
TEXT = {"type": "object", "additionalProperties": False, "required": ["en", "es"],
        "properties": {"en": {"type": "string", "minLength": 1}, "es": {"type": "string", "minLength": 1}}}
UNAVAILABLE_BODY = {"type": "object", "additionalProperties": False, "required": ["detail"],
                    "properties": {"detail": {"type": "object", "additionalProperties": False,
                    "required": ["state", "reason"], "properties": {"state": {"const": "missing"}, "reason": TEXT}}}}


def create_app(settings: Settings | None = None, contract: ContentContract | None = None) -> FastAPI:
    chosen = Settings() if settings is None else settings
    adapter = default_contract() if contract is None else contract
    store = ContentStore(REPO_ROOT / chosen.data_dir, adapter)
    if any(binding.component in {"Health", "ErrorBody", "NotFoundBody", "UnavailableBody"}
           for binding in store.registry.bindings.values()):
        raise ConfigurationError("Content schema collides with transport component")
    app = FastAPI(title="Product dormant API", version=HTTP_CONTRACT_VERSION, docs_url=None, redoc_url=None,
                  openapi_url=None, redirect_slashes=False)
    app.state.content_store = store
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.include_router(create_router(store))

    @app.get("/health", operation_id="health", responses=responses("Health", data=False), response_model=None)
    def health() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @app.get("/healthz", operation_id="healthz", responses=responses("Health", data=False), response_model=None)
    def healthz() -> JSONResponse:
        return JSONResponse({"status": "ok"})

    @app.exception_handler(NotFound)
    async def not_found(_request: Request, exc: NotFound):
        message = "unknown case" if exc.code == "case" else "no such artifact" if exc.code == "artifact" else "not found"
        return JSONResponse({"detail": message}, status_code=404)

    @app.exception_handler(Unavailable)
    async def unavailable(_request: Request, exc: Unavailable):
        reasons = {
            "missing": ("The requested document is absent from this build.", "El documento solicitado no existe en esta versión."),
            "inventory": ("The indexed artifact inventory is unavailable or inconsistent.", "El inventario de artefactos no está disponible o es inconsistente."),
            "integrity": ("The document bytes do not match their declaration.", "Los bytes del documento no coinciden con su declaración."),
            "bounds": ("The document exceeds its delivery bound.", "El documento excede su límite de entrega."),
            "changed": ("The document changed during delivery.", "El documento cambió durante la entrega."),
            "path": ("The declared document path is unavailable.", "La ruta declarada del documento no está disponible."),
            "io": ("The requested document could not be read.", "No se pudo leer el documento solicitado."),
        }
        english, spanish = reasons.get(exc.code, (
            "The document does not satisfy its data contract.", "El documento no cumple su contrato de datos.",
        ))
        return JSONResponse({"detail": {"state": "missing", "reason": {
            "en": english, "es": spanish,
        }}}, status_code=503)

    @app.exception_handler(HTTPException)
    async def http_error(_request: Request, exc: HTTPException):
        message = "Not Found" if exc.status_code == 404 else "Method Not Allowed" if exc.status_code == 405 else "request failed"
        return JSONResponse({"detail": message}, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _exc: RequestValidationError):
        return JSONResponse({"detail": "invalid request"}, status_code=422)

    @app.exception_handler(Exception)
    async def unexpected(_request: Request, exc: Exception):
        LOGGER.error("Unexpected content-service failure", exc_info=exc)
        return JSONResponse({"detail": "internal server error"}, status_code=500)

    def actual_openapi():
        if app.openapi_schema is None:
            document = get_openapi(title=app.title, version=app.version, routes=app.routes)
            schemas = document.setdefault("components", {}).setdefault("schemas", {})
            schemas.update(store.registry.openapi_components())
            schemas.update({"Health": HEALTH_BODY, "ErrorBody": ERROR_BODY, "NotFoundBody": ERROR_BODY,
                            "UnavailableBody": UNAVAILABLE_BODY})
            app.openapi_schema = document
        return app.openapi_schema

    app.openapi = actual_openapi
    return app


app = create_app()
