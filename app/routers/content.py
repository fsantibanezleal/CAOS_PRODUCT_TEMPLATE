"""Actual GET routes bound to the app-owned content store."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from ..services.content import ContentStore


def get_store(request: Request) -> ContentStore:
    return request.app.state.content_store


def responses(component: str, *, data: bool = True) -> dict:
    def body(name):
        return {"description": name, "content": {"application/json": {
            "schema": {"$ref": "#/components/schemas/" + name},
        }}}
    result = {200: body(component), 405: body("ErrorBody"), 422: body("ErrorBody"), "default": body("ErrorBody")}
    if data:
        result.update({404: body("NotFoundBody"), 503: body("UnavailableBody")})
    return result


def _response(document) -> Response:
    return Response(document.raw, media_type="application/json")


def create_router(store: ContentStore) -> APIRouter:
    router = APIRouter(prefix="/api")

    @router.get("/cases", operation_id="listCases", responses=responses(store.registry.bindings["index"].component),
                response_class=Response)
    def list_cases(content: ContentStore = Depends(get_store)) -> Response:
        return _response(content.index())

    @router.get("/cases/{case_id}/manifest", operation_id="getManifest",
                responses=responses(store.registry.bindings["manifest"].component), response_class=Response)
    def get_manifest(case_id: str, content: ContentStore = Depends(get_store)) -> Response:
        return _response(content.manifest(case_id))

    @router.get("/artifacts/{rel_path:path}", operation_id="getArtifact",
                responses=responses(store.registry.bindings["artifact"].component), response_class=Response)
    def get_artifact(rel_path: str, content: ContentStore = Depends(get_store)) -> Response:
        return _response(content.artifact(rel_path))

    @router.get("/readiness", operation_id="getReadiness",
                responses=responses(store.registry.bindings["readiness"].component), response_class=Response)
    def get_readiness(content: ContentStore = Depends(get_store)) -> Response:
        return _response(content.readiness())

    return router
