"""Current dormant HTTP2/store integration and explicit deleted-helper history.

The required synthetic bake is copied to owned temporary data. The five original
case identities retain their traversal and refusal clauses through the real
ContentStore and factory. The old helper None/empty-list/availability-overlay
results are historical API1 expectations, not current compatibility promises.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import quote

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.content_contract import ExampleContentContract  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.contracts import ArtifactPointer, NotFound, SchemaBinding, Unavailable, require  # noqa: E402


def baked_copy(tmp_path):
    source, root = ROOT / "data/derived", tmp_path / "derived"
    assert source.is_dir(), "the required synthetic bake is absent"
    shutil.copytree(source, root)
    index = json.loads((root / "manifests/index.json").read_text(encoding="utf-8"))
    assert index["n_cases"] == len(index["cases"]) == 5
    return root, index


def owned_app(root, contract=None):
    return create_app(settings=Settings(data_dir=str(root)), contract=contract)


def test_serves_the_index_every_manifest_and_every_artifact_it_names(tmp_path):
    root, expected = baked_copy(tmp_path)
    with TestClient(owned_app(root)) as client:
        store = client.app.state.content_store
        index = store.index()
        assert index.value == expected and index.value["cases"]
        assert client.get("/api/cases").content == index.raw
        count = 0
        for entry in index.value["cases"]:
            manifest = store.manifest(entry["case_id"])
            assert manifest.value["case_id"] == entry["case_id"]
            assert client.get(f"/api/cases/{entry['case_id']}/manifest").content == manifest.raw
            declarations = store.contract.artifacts(manifest.value)
            assert declarations, f"{entry['case_id']}: the manifest names no artifact"
            for declaration in declarations:
                artifact = store.artifact(declaration.path)
                response = client.get("/api/artifacts/" + declaration.path)
                assert response.status_code == 200 and response.content == artifact.raw == (root / declaration.path).read_bytes()
                count += 1
        assert count == 5


class PluralFixtureContract(ExampleContentContract):
    """Explicit plural schema with the example's original identity/lane semantics."""

    def artifacts(self, manifest):
        return tuple(ArtifactPointer(row["path"], declared_bytes=int(row["bytes"])) for row in manifest["artifacts"])

    def validate_artifact(self, pointer, manifest, artifact):
        row = next(row for row in manifest["artifacts"] if row["path"] == pointer.path)
        require(artifact["case_id"] == manifest["case_id"])
        require(artifact["schema"] == row["trace_schema"])
        require(len({len(artifact[key]) for key in ("t", "S", "I", "R")}) == 1)


def test_reads_both_forms_of_a_manifest(tmp_path):
    for form, expected_paths in (("single", ["A/trace.json"]), ("plural", ["B/v1.json", "B/v2.json"])):
        case_root = tmp_path / form
        case_root.mkdir()
        root, index = baked_copy(case_root)
        entry = index["cases"][0]
        index.update(n_cases=1, default_case=entry["case_id"], cases=[entry])
        (root / "manifests/index.json").write_text(json.dumps(index), encoding="utf-8")
        manifest_path = root / entry["manifest_path"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        original = deepcopy(manifest["artifact"])
        declarations = []
        for relative in expected_paths:
            target = root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / original["path"], target)
            declarations.append({**original, "path": relative, "bytes": target.stat().st_size})
        contract = ExampleContentContract()
        if form == "single":
            manifest["artifact"] = declarations[0]
        else:
            schema = json.loads(contract.schemas["manifest"].path.read_text(encoding="utf-8"))
            item = schema["properties"].pop("artifact")
            schema["properties"]["artifacts"] = {"type": "array", "minItems": 1, "items": item}
            schema["required"] = ["artifacts" if field == "artifact" else field for field in schema["required"]]
            schema_path = case_root / "plural-manifest.schema.json"
            schema_path.write_text(json.dumps(schema), encoding="utf-8")
            bindings = dict(contract.schemas)
            bindings["manifest"] = SchemaBinding(schema_path, "CaseManifest")
            contract = PluralFixtureContract(schemas=bindings)
            manifest["artifacts"] = declarations
            del manifest["artifact"]
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with TestClient(owned_app(root, contract), raise_server_exceptions=False) as client:
            store = client.app.state.content_store
            document = store.manifest(entry["case_id"])
            assert [pointer.path for pointer in contract.artifacts(document.value)] == expected_paths
            for relative in expected_paths:
                assert store.artifact(relative).raw == (root / relative).read_bytes()
                response = client.get("/api/artifacts/" + relative)
                assert response.status_code == 200 and response.content == (root / relative).read_bytes()
            # Deleted API1 artifact_paths({}) returned []; current closed schemas refuse the empty manifest.
            manifest_path.write_text("{}", encoding="utf-8")
            with pytest.raises(Unavailable) as failure:
                store.manifest(entry["case_id"])
            assert failure.value.code == "schema"
            assert client.get(f"/api/cases/{entry['case_id']}/manifest").status_code == 503


def test_nothing_outside_the_derived_root(tmp_path, monkeypatch):
    from app.services import content

    root, _ = baked_copy(tmp_path)
    with TestClient(owned_app(root)) as client:
        store = client.app.state.content_store
        assert store.index().value["cases"]
        original_open, opened = content.os.open, []

        def observe_open(path, *args, **kwargs):
            opened.append(Path(path))
            return original_open(path, *args, **kwargs)

        with monkeypatch.context() as ports:
            ports.setattr(content.os, "open", observe_open)
            for relative in ("../../VERSION", "manifests/../../../pyproject.toml", "../../package.json"):
                with pytest.raises(NotFound):
                    store.artifact(relative)
                response = client.get("/api/artifacts/" + quote(relative, safe=""))
                assert response.status_code == 404
            for case_id in ("../index", "..\\index"):
                with pytest.raises(NotFound):
                    store.manifest(case_id)
                response = client.get("/api/cases/" + quote(case_id, safe="") + "/manifest")
                assert response.status_code == 404
            assert opened == [], "no outside target or index contents were opened"


def test_an_absent_index_is_none_not_an_empty_index(tmp_path, monkeypatch):
    """Deleted helpers returned None; HTTP2 now raises typed absence and returns503."""
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    with TestClient(owned_app(tmp_path), raise_server_exceptions=False) as client:
        store = client.app.state.content_store
        for operation, arguments, url in ((store.index, (), "/api/cases"),
                                           (store.readiness, (), "/api/readiness"),
                                           (store.manifest, ("EX01_subcritical",), "/api/cases/EX01_subcritical/manifest")):
            with pytest.raises(Unavailable) as failure:
                operation(*arguments)
            assert failure.value.code == "missing"
            response = client.get(url)
            assert response.status_code == 503 and "cases" not in response.json()
            body = response.json()["detail"]
            assert body["state"] == "missing" and body["reason"]["en"] and body["reason"]["es"]
            assert str(tmp_path) not in response.text


def test_readiness_is_the_committed_document_with_the_api_row_available(tmp_path):
    """Preserve API1 overlay as explicit history; current HTTP2 returns original bytes."""
    root, _ = baked_copy(tmp_path)
    raw = (root / "readiness.json").read_bytes()
    doc = json.loads(raw)
    api = next(row for row in doc["contracts"] if row["id"] == "api")
    historical = deepcopy(doc)
    old_api = next(row for row in historical["contracts"] if row["id"] == "api")
    old_api.update(state="available", provenance="real", reason=None, missing=[])
    assert (old_api["state"], old_api["provenance"], old_api["reason"], old_api["missing"]) == ("available", "real", None, [])
    assert historical != doc and (api["state"], api["provenance"]) == ("missing", None)
    others = [row for row in doc["contracts"] if row["id"] != "api"]
    assert others and len(doc["contracts"]) == 6
    assert [row for row in historical["contracts"] if row["id"] != "api"] == others
    with TestClient(owned_app(root)) as client:
        assert client.app.state.content_store.readiness().raw == raw
        plain = client.get("/api/readiness", headers={"Accept-Encoding": "identity"})
        compressed = client.get("/api/readiness", headers={"Accept-Encoding": "gzip"})
        assert plain.status_code == compressed.status_code == 200
        assert plain.content == compressed.content == raw and plain.json() == doc
        assert plain.json() != historical
        assert (root / "readiness.json").read_bytes() == raw
