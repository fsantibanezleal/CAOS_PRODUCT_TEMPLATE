"""Catalog row api 2.0.0: the dormant FastAPI app serves every committed document as docs/contracts/api.openapi.json
declares, answers 503 with the declared state when a document is absent, 404 for an unknown case or artifact, and never
leaves the derived root. DATA_DIR selects the tree (the swap test runs the same assertions on the provider fixture tree
and on the bake)."""
from __future__ import annotations

import sys
from contextlib import ExitStack
from contextvars import ContextVar
from pathlib import Path

import pytest
from contract_schemas import DERIVED_ROOTS, OPENAPI, ROOT, load_json, response_errors

from fastapi.testclient import TestClient  # noqa: E402

sys.path.insert(0, str(ROOT))

HISTORICAL_V1_UNAVAILABLE_INDEX = {"en": "The pipeline has not baked this build.", "es": "El pipeline no ha generado esta versión."}
HISTORICAL_V1_UNAVAILABLE_READINESS = {"en": "The readiness document is not in this build.",
                         "es": "El documento de disponibilidad no está en esta versión."}


MISSING_REASON = {"en": "The requested document is absent from this build.",
                  "es": "El documento solicitado no existe en esta versión."}
INVALID_REASON = {"en": "The document does not satisfy its data contract.",
                  "es": "El documento no cumple su contrato de datos."}
_CLIENT_OWNER = ContextVar("legacy_api_client_owner")


@pytest.fixture(autouse=True)
def close_every_client():
    """Every actual client is entered and drained by its test's exact owner."""
    with ExitStack() as owner:
        token = _CLIENT_OWNER.set(owner)
        try:
            yield
        finally:
            _CLIENT_OWNER.reset(token)


def client(monkeypatch: pytest.MonkeyPatch, data_dir) -> TestClient:
    monkeypatch.setenv("DATA_DIR", str(data_dir))
    from app.main import create_app

    return _CLIENT_OWNER.get().enter_context(TestClient(create_app(), raise_server_exceptions=False))


def get_checked(c: TestClient, path: str, template: str, expect: int):
    """GET ``path``, require ``expect`` and the body the OpenAPI document declares for ``template``."""
    r = c.get(path)
    assert r.status_code == expect, f"{path}: {r.status_code} {r.text[:200]}"
    body = r.json()
    assert response_errors(template, "get", expect, body) == [], path
    return body


def route_sets(app, document: dict) -> tuple[set, set]:
    """(routes the app serves, routes the OpenAPI ``document`` declares), each as (path, METHOD). The app's own generated
    schema lists every route the app serves (included routers are wrapped in fastapi 0.143); it is cached, so a route
    mounted after the first call needs the cache dropped."""
    app.openapi_schema = None
    from fastapi.routing import iter_route_contexts
    generated = {(p, m.upper()) for p, ops in app.openapi()["paths"].items() for m in ops}
    served = {(row.path_format, method) for row in iter_route_contexts(app.routes) for method in row.methods or ()}
    assert served == generated, "actual mounted routes must match actual generated metadata"
    declared = {(p, m.upper()) for p, ops in document["paths"].items() for m in ops}
    return served, declared


def test_routes_match_the_openapi_document(monkeypatch, tmp_path):
    served, declared = route_sets(client(monkeypatch, tmp_path).app, load_json(OPENAPI))
    assert served == declared


def test_adversarial_an_undeclared_route_and_a_missing_route_fail_the_comparison(monkeypatch, tmp_path):
    document = load_json(OPENAPI)
    # a route the app serves and the document does not declare
    app = client(monkeypatch, tmp_path).app

    @app.get("/api/planted")
    def planted() -> dict:
        return {}

    served, declared = route_sets(app, document)
    assert served != declared and served - declared == {("/api/planted", "GET")}, (served - declared, declared - served)
    # a route the document declares and the app does not serve: a path removed from a copy of the document...
    app = client(monkeypatch, tmp_path).app
    path = "/api/cases"
    assert path in document["paths"], "the plant would remove nothing"
    shorter = {**document, "paths": {p: ops for p, ops in document["paths"].items() if p != path}}
    served, declared = route_sets(app, shorter)
    assert served != declared and {p for p, _ in served - declared} == {path}, (served - declared, declared - served)
    # ...and a path declared that the app never mounts
    longer = {**document, "paths": {**document["paths"], "/api/never-mounted": {"get": {}}}}
    served, declared = route_sets(app, longer)
    assert declared - served == {("/api/never-mounted", "GET")}, (served - declared, declared - served)


def assert_serves_everything(c: TestClient) -> int:
    assert get_checked(c, "/health", "/health", 200) == {"status": "ok"}
    get_checked(c, "/healthz", "/healthz", 200)
    index = get_checked(c, "/api/cases", "/api/cases", 200)
    assert index["cases"]
    n_artifacts = 0
    for e in index["cases"]:
        m = get_checked(c, f"/api/cases/{e['case_id']}/manifest", "/api/cases/{case_id}/manifest", 200)
        paths = [m["artifact"]["path"]] if "artifact" in m else [a["path"] for a in m["artifacts"]]
        for rel in paths:
            get_checked(c, f"/api/artifacts/{rel}", "/api/artifacts/{rel_path}", 200)
            n_artifacts += 1
    ready = get_checked(c, "/api/readiness", "/api/readiness", 200)
    api = next(e for e in ready["contracts"] if e["id"] == "api")
    assert (api["state"], api["provenance"]) == ("missing", None)
    assert len(ready["contracts"]) == 6 and all(row["id"] != "readiness" for row in ready["contracts"])
    raw = (c.app.state.content_store.root / "readiness.json").read_bytes()
    assert ready == load_json(c.app.state.content_store.root / "readiness.json")
    plain = c.get("/api/readiness", headers={"Accept-Encoding": "identity"})
    compressed = c.get("/api/readiness", headers={"Accept-Encoding": "gzip"})
    assert plain.content == compressed.content == raw
    assert (c.app.state.content_store.root / "readiness.json").read_bytes() == raw
    return n_artifacts


def test_responses_match_the_openapi_document(monkeypatch):
    assert assert_serves_everything(client(monkeypatch, DERIVED_ROOTS["bake"])) >= 5


def test_swap_fixture_tree_and_bake(monkeypatch):
    for which in ("fixture", "bake"):
        count = assert_serves_everything(client(monkeypatch, DERIVED_ROOTS[which]))
        assert count >= 1, which
        assert count == (1 if which == "fixture" else 5), which


def test_adversarial_503_when_documents_are_absent(monkeypatch, tmp_path):
    c = client(monkeypatch, tmp_path)
    for path, template, reason in (("/api/cases", "/api/cases", MISSING_REASON),
                                   ("/api/cases/EX01_subcritical/manifest", "/api/cases/{case_id}/manifest", MISSING_REASON),
                                   ("/api/artifacts/EX01_subcritical/trace.json", "/api/artifacts/{rel_path}", MISSING_REASON),
                                   ("/api/readiness", "/api/readiness", MISSING_REASON)):
        body = get_checked(c, path, template, 503)
        assert body == {"detail": {"state": "missing", "reason": reason}}, path
        assert str(tmp_path) not in str(body) and "cases" not in body
    assert "cases" not in c.get("/api/cases").json()  # never the old empty-index body


def test_adversarial_404_bodies_and_nothing_outside_the_root(monkeypatch):
    c = client(monkeypatch, DERIVED_ROOTS["bake"])
    assert get_checked(c, "/api/cases/NOPE/manifest", "/api/cases/{case_id}/manifest", 404) == {"detail": "unknown case"}
    for bad in ("..%5Cindex", ".hidden", "..", "%2e%2e"):
        r = c.get(f"/api/cases/{bad}/manifest")
        assert r.status_code == 404 and response_errors("/api/cases/{case_id}/manifest", "get", 404, r.json()) == [], bad
    for rel in ("EX01_subcritical/nope.json", "../../VERSION", "..%2F..%2FVERSION", "%2e%2e/%2e%2e/package.json",
                "..%5C..%5CVERSION", "manifests/..%2F..%2F..%2FVERSION", "manifests/.gitkeep", "manifests",
                "EX01_subcritical", "readiness.json.txt"):
        r = c.get(f"/api/artifacts/{rel}")
        assert r.status_code == 404, rel
        assert r.json() == {"detail": "no such artifact"} or response_errors(
            "/api/artifacts/{rel_path}", "get", 404, r.json()) == [], rel
    assert c.get("/api/artifacts/EX01_subcritical/trace.json").status_code == 200


def test_get_only(monkeypatch):
    c = client(monkeypatch, DERIVED_ROOTS["bake"])
    for method in ("post", "put", "patch", "delete"):
        assert getattr(c, method)("/api/cases").status_code == 405, method
    index = get_checked(c, "/api/cases", "/api/cases", 200)
    entry = index["cases"][0]
    manifest = load_json(DERIVED_ROOTS["bake"] / entry["manifest_path"])
    for template in load_json(OPENAPI)["paths"]:
        url = template.replace("{case_id}", entry["case_id"]).replace("{rel_path}", manifest["artifact"]["path"])
        for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"):
            response = c.request(method, url)
            assert response.status_code == 405 and response.headers["allow"] == "GET"
            if method == "HEAD":
                assert response.content == b""
            else:
                assert response.json() == {"detail": "Method Not Allowed"}
                assert response_errors(template, "get", 405, response.json()) == []


def test_adversarial_only_indexed_documents_are_served(monkeypatch):
    """The declared bodies of /api/artifacts are traces and of /api/cases/{id}/manifest manifests: a document that is
    neither (the readiness, the index, a manifest read as an artifact, the index read as a case) is a 404."""
    c = client(monkeypatch, DERIVED_ROOTS["bake"])
    for rel in ("readiness.json", "manifests/index.json", "manifests/EX02_epidemic.json"):
        body = get_checked(c, f"/api/artifacts/{rel}", "/api/artifacts/{rel_path}", 404)
        assert body == {"detail": "no such artifact"}, rel
    body = get_checked(c, "/api/cases/index/manifest", "/api/cases/{case_id}/manifest", 404)
    assert body == {"detail": "unknown case"}


def test_every_document_under_the_root_is_served_as_declared_or_404(monkeypatch):
    """No path under data/derived answers 200 with a body that fails the OpenAPI response schema."""
    c = client(monkeypatch, DERIVED_ROOTS["bake"])
    documents = sorted(DERIVED_ROOTS["bake"].rglob("*.json"))
    assert documents, "the required bake traversal must be nonempty"
    for p in documents:
        rel = p.relative_to(DERIVED_ROOTS["bake"]).as_posix()
        r = c.get(f"/api/artifacts/{rel}")
        assert r.status_code in (200, 404), rel
        assert response_errors("/api/artifacts/{rel_path}", "get", r.status_code, r.json()) == [], rel
        stem = p.stem
        r = c.get(f"/api/cases/{stem}/manifest")
        assert r.status_code in (200, 404), stem
        assert response_errors("/api/cases/{case_id}/manifest", "get", r.status_code, r.json()) == [], stem


def corrupt_copy(tmp_path, rel: str):
    """A copy of the bake with the document ``rel`` replaced by text that is not JSON."""
    import shutil

    root = tmp_path / "derived"
    shutil.copytree(DERIVED_ROOTS["bake"], root)
    from app.config import Settings
    from app.main import create_app
    if rel == "manifests/index.json":
        url = "/api/cases"
    elif rel == "readiness.json":
        url = "/api/readiness"
    elif rel.startswith("manifests/"):
        url = "/api/cases/" + Path(rel).stem + "/manifest"
    else:
        url = "/api/artifacts/" + rel
    with TestClient(create_app(settings=Settings(data_dir=str(root)))) as healthy:
        assert healthy.get(url).status_code == 200
    (root / rel).write_text("{not json", encoding="utf-8")
    if not rel.startswith("manifests/") and rel != "readiness.json":
        # Preserve malformed-JSON intent while satisfying the current raw-size admission.
        import json
        index = load_json(root / "manifests/index.json")
        matched = 0
        for entry in index["cases"]:
            path = root / entry["manifest_path"]
            manifest = load_json(path)
            if manifest["artifact"]["path"] == rel:
                manifest["artifact"]["bytes"] = (root / rel).stat().st_size
                path.write_text(json.dumps(manifest), encoding="utf-8")
                matched += 1
        assert matched == 1
    return root


def unreadable(_rel: str) -> dict:
    """Current fixed safe JSON-contract failure; filenames stay private."""
    return {"detail": {"state": "missing", "reason": INVALID_REASON}}


def test_adversarial_an_unreadable_index_is_a_503(monkeypatch, tmp_path):
    c = client(monkeypatch, corrupt_copy(tmp_path, "manifests/index.json"))
    for path, template in (("/api/cases", "/api/cases"), ("/api/cases/EX01_subcritical/manifest", "/api/cases/{case_id}/manifest"),
                           ("/api/artifacts/EX01_subcritical/trace.json", "/api/artifacts/{rel_path}")):
        assert get_checked(c, path, template, 503) == unreadable("manifests/index.json"), path


def test_an_unreadable_manifest_is_a_503(monkeypatch, tmp_path):
    c = client(monkeypatch, corrupt_copy(tmp_path, "manifests/EX01_subcritical.json"))
    body = get_checked(c, "/api/cases/EX01_subcritical/manifest", "/api/cases/{case_id}/manifest", 503)
    assert body == unreadable("manifests/EX01_subcritical.json")
    assert c.get("/api/cases/EX02_epidemic/manifest").status_code == 200  # the other cases work


def test_an_unreadable_artifact_is_a_503(monkeypatch, tmp_path):
    c = client(monkeypatch, corrupt_copy(tmp_path, "EX01_subcritical/trace.json"))
    # The artifact operation has its own declared503 response.
    body = get_checked(c, "/api/artifacts/EX01_subcritical/trace.json", "/api/artifacts/{rel_path}", 503)
    assert body == unreadable("EX01_subcritical/trace.json")


def test_an_unreadable_readiness_is_a_503(monkeypatch, tmp_path):
    c = client(monkeypatch, corrupt_copy(tmp_path, "readiness.json"))
    body = get_checked(c, "/api/readiness", "/api/readiness", 503)
    assert body == unreadable("readiness.json")
