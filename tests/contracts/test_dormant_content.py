"""Test-first dormant content controls, using authored copies of actual data.

The example bake is synthetic and the provider is structural test data. Neither
is authentic domain evidence. These tests exercise the unchanged service through
in-process ASGI requests; they start no socket server or scientific producer.
The explicit-factory test identifies a new API gap separately from behavior REDs.
"""
from __future__ import annotations

from collections.abc import Callable
import inspect
import json
from pathlib import Path
import shutil
import sys

from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.main import create_app  # noqa: E402

ClientFactory = Callable[[Path], TestClient]


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=True) + "\n", encoding="utf-8")


def schema_errors(name: str, value) -> list[str]:
    schema = read_json(ROOT / "docs/contracts/schemas" / f"{name}.schema.json")
    return [error.message for error in Draft202012Validator(schema).iter_errors(value)]


def component_errors(name: str, value) -> list[str]:
    document = read_json(ROOT / "docs/contracts/api.openapi.json")
    schema = {"components": document["components"], "$ref": f"#/components/schemas/{name}"}
    return [error.message for error in Draft202012Validator(schema).iter_errors(value)]


def assert_valid_tree(root: Path) -> dict:
    """Establish the real source contract before any authored corruption."""
    index = read_json(root / "manifests/index.json")
    assert schema_errors("case-index", index) == []
    assert index["n_cases"] == len(index["cases"]) > 0
    assert index["default_case"] in {row["case_id"] for row in index["cases"]}
    for entry in index["cases"]:
        manifest = read_json(root / entry["manifest_path"])
        assert schema_errors("case-manifest", manifest) == []
        assert manifest["case_id"] == entry["case_id"]
        artifact = root / manifest["artifact"]["path"]
        assert artifact.stat().st_size == manifest["artifact"]["bytes"]
        trace = read_json(artifact)
        assert schema_errors("trace", trace) == []
        assert trace["case_id"] == entry["case_id"]
        assert len({len(trace[key]) for key in ("t", "S", "I", "R")}) == 1
    readiness = read_json(root / "readiness.json")
    assert schema_errors("readiness", readiness) == []
    assert len(readiness["contracts"]) == 6  # seven catalog rows, self-row omitted
    api = next(row for row in readiness["contracts"] if row["id"] == "api")
    assert api["state"] == "missing" and api["provenance"] is None
    return index


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    source = ROOT / "docs/contracts/fixtures/data/derived"
    assert source.is_dir(), "the required structural provider is absent"
    target = tmp_path / "provider"
    shutil.copytree(source, target)
    assert_valid_tree(target)
    return target


@pytest.fixture
def bake(tmp_path: Path) -> Path:
    source = ROOT / "data/derived"
    assert source.is_dir(), "the required current example bake is absent"
    target = tmp_path / "bake"
    shutil.copytree(source, target)
    assert_valid_tree(target)
    return target


@pytest.fixture
def make_client(monkeypatch: pytest.MonkeyPatch):
    clients: list[TestClient] = []

    def build(root: Path) -> TestClient:
        # Reach existing behavior via its current API. This compatibility helper
        # does not pretend the reviewed settings/contract API already exists.
        monkeypatch.setenv("DATA_DIR", str(root))
        client = TestClient(create_app(), raise_server_exceptions=False)
        clients.append(client)
        return client

    yield build
    for client in clients:
        client.close()


def selected(root: Path) -> tuple[Path, dict, Path]:
    entry = read_json(root / "manifests/index.json")["cases"][0]
    manifest_path = root / entry["manifest_path"]
    manifest = read_json(manifest_path)
    return manifest_path, manifest, root / manifest["artifact"]["path"]


def artifact_request(root: Path) -> str:
    return "/api/artifacts/" + selected(root)[1]["artifact"]["path"]


def replace_artifact(root: Path, raw: bytes) -> None:
    manifest_path, manifest, path = selected(root)
    path.write_bytes(raw)
    # Keep the declared size correct to isolate JSON/schema admission defects.
    manifest["artifact"]["bytes"] = len(raw)
    write_json(manifest_path, manifest)


def assert_unavailable(response) -> None:
    assert response.status_code == 503, response.text[:300]
    body = response.json()
    assert component_errors("UnavailableBody", body) == []
    assert body["detail"]["state"] == "missing"
    assert body["detail"]["reason"]["en"]
    assert body["detail"]["reason"]["es"]
    assert "cases" not in body


def test_health_provider_and_bake_are_valid_controls(tree, bake, make_client):
    """Existing health and both complete tiny input trees must really work."""
    for root in (tree, bake):
        client = make_client(root)
        assert client.get("/health").json() == {"status": "ok"}
        assert client.get("/healthz").status_code == 200
        index = read_json(root / "manifests/index.json")
        response = client.get("/api/cases")
        assert response.status_code == 200 and response.json() == index
        for entry in index["cases"]:
            manifest = read_json(root / entry["manifest_path"])
            response = client.get(f"/api/cases/{entry['case_id']}/manifest")
            assert response.status_code == 200 and response.json() == manifest
            response = client.get("/api/artifacts/" + manifest["artifact"]["path"])
            assert response.status_code == 200
            assert response.json() == read_json(root / manifest["artifact"]["path"])
            assert schema_errors("trace", response.json()) == []


def test_adversarial_app_roots_are_isolated(tree, bake, make_client):
    expected_a = read_json(tree / "manifests/index.json")
    expected_b = read_json(bake / "manifests/index.json")
    assert expected_a != expected_b, "root-isolation control requires distinct trees"
    client_a = make_client(tree)
    client_b = make_client(bake)
    assert client_b.get("/api/cases").json() == expected_b
    response = client_a.get("/api/cases")
    assert response.status_code == 200 and response.json() == expected_a


@pytest.mark.parametrize("document", ["index", "manifest", "artifact", "readiness"])
@pytest.mark.parametrize("wrong", [None, [], 17, {}], ids=["null", "array", "scalar", "object"])
def test_adversarial_wrong_shaped_documents_are_unavailable(tree, make_client, document, wrong):
    manifest_path, manifest, _ = selected(tree)
    if document == "index":
        write_json(tree / "manifests/index.json", wrong)
        url = "/api/cases"
    elif document == "manifest":
        write_json(manifest_path, wrong)
        url = f"/api/cases/{manifest['case_id']}/manifest"
    elif document == "artifact":
        url = artifact_request(tree)
        replace_artifact(tree, (json.dumps(wrong) + "\n").encode())
    else:
        write_json(tree / "readiness.json", wrong)
        url = "/api/readiness"
    assert_unavailable(make_client(tree).get(url))


@pytest.mark.parametrize("token", ["invalid-utf8", "bom", "duplicate", "nan", "unsafe-int", "surrogate"])
def test_adversarial_invalid_json_domain_is_unavailable(tree, make_client, token):
    trace = read_json(selected(tree)[2])
    if token == "invalid-utf8":
        raw = b"\xff"
    elif token == "bom":
        raw = b"\xef\xbb\xbf" + selected(tree)[2].read_bytes()
    elif token == "duplicate":
        original = json.dumps(trace, ensure_ascii=True)
        raw = ('{"case_id":' + json.dumps(trace["case_id"]) + "," + original[1:]).encode()
    else:
        if token == "nan":
            trace["summary"]["peak_I"] = float("nan")
        elif token == "unsafe-int":
            trace["summary"]["peak_I"] = 9007199254740992
        else:
            trace["case_id"] = "\ud800"
        raw = json.dumps(trace, ensure_ascii=True).encode()
    url = artifact_request(tree)
    replace_artifact(tree, raw)
    assert_unavailable(make_client(tree).get(url))


@pytest.mark.parametrize("number", [0.125, 9007199254740992.0, 1e300])
def test_finite_floating_number_tokens_remain_valid_controls(tree, make_client, number):
    trace = read_json(selected(tree)[2])
    trace["summary"]["peak_I"] = number
    assert schema_errors("trace", trace) == [], "generic number remains schema-valid"
    url = artifact_request(tree)
    replace_artifact(tree, json.dumps(trace).encode())
    response = make_client(tree).get(url)
    assert response.status_code == 200 and response.json()["summary"]["peak_I"] == number


def test_adversarial_declared_artifact_size_is_enforced(tree, make_client):
    path, manifest, _ = selected(tree)
    manifest["artifact"]["bytes"] += 1
    write_json(path, manifest)
    assert_unavailable(make_client(tree).get(artifact_request(tree)))


@pytest.mark.parametrize("extra,expected", [(0, 200), (1, 503)])
def test_adversarial_index_read_limit(tree, make_client, extra, expected):
    # Whitespace is a read-boundary fixture, never a representative benchmark.
    path = tree / "manifests/index.json"
    raw = path.read_bytes()
    limit = 1024 * 1024
    path.write_bytes(raw + b" " * (limit + extra - len(raw)))
    response = make_client(tree).get("/api/cases")
    if expected == 503:
        assert_unavailable(response)
    else:
        assert response.status_code == 200 and response.json() == read_json(path)


@pytest.mark.parametrize("known", [True, False], ids=["known", "unknown"])
def test_adversarial_corrupt_inventory_propagates_unavailability(bake, make_client, known):
    index = read_json(bake / "manifests/index.json")
    assert len(index["cases"]) > 1
    broken, healthy = index["cases"][:2]
    healthy_manifest = read_json(bake / healthy["manifest_path"])
    (bake / broken["manifest_path"]).write_bytes(b"{not json")
    client = make_client(bake)
    assert client.get("/api/cases").status_code == 200
    assert client.get(f"/api/cases/{healthy['case_id']}/manifest").status_code == 200
    path = healthy_manifest["artifact"]["path"] if known else "unindexed/unknown.json"
    assert_unavailable(client.get("/api/artifacts/" + path))


def test_adversarial_indexed_missing_manifest_is_unavailable(tree, make_client):
    path, manifest, _ = selected(tree)
    path.unlink()
    assert_unavailable(make_client(tree).get(f"/api/cases/{manifest['case_id']}/manifest"))


def test_adversarial_readiness_is_immutable(tree, make_client):
    path = tree / "readiness.json"
    original = path.read_bytes()
    expected = read_json(path)
    response = make_client(tree).get("/api/readiness")
    assert response.status_code == 200
    assert path.read_bytes() == original, "HTTP must never rewrite the stored document"
    assert response.json() == expected, "liveness must not upgrade the committed api row"
    assert response.content == original, "return the admitted original bytes"


@pytest.mark.parametrize("url", ["/docs", "/redoc", "/openapi.json", "/api/cases/"])
def test_adversarial_no_hidden_docs_or_slash_redirects(tree, make_client, url):
    response = make_client(tree).get(url, follow_redirects=False)
    assert response.status_code == 404, (response.status_code, response.text[:100])


def test_adversarial_no_hidden_cors_preflight(tree, make_client):
    response = make_client(tree).options("/api/cases", headers={
        "Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET",
    })
    assert response.status_code == 405, response.text
    assert response.headers["allow"] == "GET"


def test_existing_unknown_and_unsupported_requests_are_controls(tree, make_client):
    client = make_client(tree)
    for path in ("/not-a-route", "/api/cases/unknown/manifest", "/api/artifacts/readiness.json",
                 "/api/artifacts/manifests/index.json", "/api/artifacts/..%5C..%5CVERSION"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 404, path
        assert component_errors("NotFoundBody", response.json()) == []
    for method in ("post", "put", "patch", "delete", "head", "options"):
        response = getattr(client, method)("/api/cases")
        assert response.status_code == 405, method
        assert response.headers["allow"] == "GET"


def test_adversarial_explicit_factory_interface_gap_is_separate():
    """A missing reviewed API is a separate RED, not every behavior test's setup."""
    parameters = inspect.signature(create_app).parameters
    assert {"settings", "contract"} <= set(parameters), "reviewed explicit factory API is absent"


def foundation_registry(tmp_path: Path, schema: dict):
    """An explicitly authored local schema, never a domain-data provider."""
    from app.services.contracts import SchemaBinding, SchemaRegistry

    path = tmp_path / "authored.schema.json"
    write_json(path, schema)
    binding = SchemaBinding(path, "AuthoredFixture")
    return SchemaRegistry(dict.fromkeys(("index", "manifest", "artifact", "readiness"), binding))


@pytest.mark.parametrize("raw", [
    b'\xef\xbb\xbf{}', b'\xff', b'{"x":1,"x":2}', b'{"x":1,"\\u0078":2}',
    b'{"x":NaN}', b'{"x":Infinity}', b'{"x":1e309}', b'{"x":9007199254740992}',
    b'{"x":-9007199254740992}', b'{"x":"\\ud800"}', b'{"\\ud800":1}',
])
def test_contract_foundation_rejects_invalid_json_envelopes(raw):
    from app.services.contracts import Unavailable, decode_json

    with pytest.raises(Unavailable):
        decode_json(raw)


def test_contract_foundation_depth_boundary_and_cycles():
    from app.services.contracts import Unavailable, decode_json, validate_json_domain

    assert decode_json(b"[" * 128 + b"0" + b"]" * 128) is not None
    with pytest.raises(Unavailable):
        decode_json(b"[" * 129 + b"0" + b"]" * 129)
    cyclic = []
    cyclic.append(cyclic)
    with pytest.raises(Unavailable):
        validate_json_domain(cyclic)


@pytest.mark.parametrize("number", [9007199254740992.0, 1e300])
def test_contract_foundation_keeps_float_numbers_but_bounds_integer_fields(tmp_path, number):
    from app.services.contracts import Unavailable, decode_json

    schema = {"type": "object", "properties": {"n": {"type": "number"}, "i": {"type": "integer"}},
              "required": ["n", "i"], "additionalProperties": False}
    registry = foundation_registry(tmp_path, schema)
    value = decode_json(json.dumps({"n": number, "i": 1.0}).encode())
    registry.validate("artifact", value)
    for wrong in (number, True, 1.5):
        with pytest.raises(Unavailable):
            registry.validate("artifact", {"n": number, "i": wrong})


def test_contract_foundation_local_refs_and_schema_defects(tmp_path):
    from app.services.contracts import ConfigurationError, Unavailable

    schema = {"type": "object", "$defs": {"count": {"type": "integer"}},
              "properties": {"count": {"$ref": "#/$defs/count"}}, "required": ["count"]}
    registry = foundation_registry(tmp_path, schema)
    registry.validate("index", {"count": 2})
    with pytest.raises(Unavailable):
        registry.validate("index", {"count": False})
    with pytest.raises(ConfigurationError):
        foundation_registry(tmp_path, {"$ref": "https://unregistered.invalid/schema.json"})
    write_json(tmp_path / "neighbor.schema.json", {"type": "object"})
    with pytest.raises(ConfigurationError):
        foundation_registry(tmp_path, {"$ref": "neighbor.schema.json"})


def test_contract_foundation_limits_are_frozen_and_only_stricter():
    from dataclasses import FrozenInstanceError
    from app.services.contracts import ConfigurationError, ContentLimits

    limits = ContentLimits(index_bytes=256)
    assert limits.index_bytes == 256
    with pytest.raises(FrozenInstanceError):
        limits.index_bytes = 512
    for invalid in (0, -1, True, 2 * 1024 * 1024):
        with pytest.raises(ConfigurationError):
            ContentLimits(index_bytes=invalid)


def collision_bindings(tmp_path: Path, *, shared: bool):
    from app.services.contracts import SchemaBinding

    result = {}
    for role, tag in (("index", "first"), ("manifest", "second")):
        path = tmp_path / f"{tag}.schema.json"
        identity = "shared" if shared else tag
        write_json(path, {"$id": f"https://schemas.invalid/{identity}", "type": "object",
                          "$defs": {"tag": {"const": tag}},
                          "properties": {"kind": {"$ref": "#/$defs/tag"}}, "required": ["kind"]})
        result[role] = SchemaBinding(path, tag.title())
    result["artifact"], result["readiness"] = result["index"], result["manifest"]
    return result


def test_adversarial_schema_identity_collision_is_configuration_failure(tmp_path):
    from app.services.contracts import ConfigurationError, SchemaRegistry

    with pytest.raises(ConfigurationError):
        SchemaRegistry(collision_bindings(tmp_path, shared=True))


def test_distinct_schema_identities_validate_their_own_definitions(tmp_path):
    from app.services.contracts import SchemaRegistry, Unavailable

    registry = SchemaRegistry(collision_bindings(tmp_path, shared=False))
    registry.validate("index", {"kind": "first"})
    registry.validate("manifest", {"kind": "second"})
    with pytest.raises(Unavailable):
        registry.validate("index", {"kind": "second"})


def test_adversarial_actual_file_change_during_descriptor_read_is_unavailable(tree, make_client, monkeypatch):
    """Narrow actual I/O hook mutates only the copied test input after reading."""
    from app.services import content

    client = make_client(tree)
    path = tree / "manifests/index.json"
    original_fstat = content.os.fstat
    calls = 0

    def changed_after_read(descriptor):
        nonlocal calls
        calls += 1
        if calls == 2:
            path.write_bytes(path.read_bytes() + b" ")
        return original_fstat(descriptor)

    monkeypatch.setattr(content.os, "fstat", changed_after_read)
    response = client.get("/api/cases")
    assert calls >= 2, "the actual descriptor before/after boundary was reached"
    assert_unavailable(response)
    assert "changed" in response.json()["detail"]["reason"]["en"]


def mark_reparse_ancestor(monkeypatch, ancestor: Path) -> None:
    """Narrow Windows metadata port on a real directory, not an admission stub."""
    from types import SimpleNamespace

    original = Path.lstat

    def observed(path, *args, **kwargs):
        info = original(path, *args, **kwargs)
        if path == ancestor:
            values = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
            values["st_file_attributes"] = getattr(info, "st_file_attributes", 0) | 0x400
            return SimpleNamespace(**values)
        return info

    monkeypatch.setattr(Path, "lstat", observed)


def test_adversarial_data_root_reparse_ancestor_is_unavailable(tree, make_client, monkeypatch):
    mark_reparse_ancestor(monkeypatch, tree.parent)
    client = make_client(tree)
    assert client.get("/health").status_code == 200
    assert_unavailable(client.get("/api/cases"))


def test_adversarial_schema_reparse_ancestor_refuses_configuration(tmp_path, monkeypatch):
    from app.services.contracts import ConfigurationError, SchemaBinding, SchemaRegistry

    directory = tmp_path / "schema-parent" / "contracts"
    directory.mkdir(parents=True)
    path = directory / "authored.schema.json"
    write_json(path, {"type": "object"})
    bindings = dict.fromkeys(("index", "manifest", "artifact", "readiness"), SchemaBinding(path, "Authored"))
    mark_reparse_ancestor(monkeypatch, directory.parent)
    with pytest.raises(ConfigurationError):
        SchemaRegistry(bindings)


def test_adversarial_raw_integrity_precedes_json_and_schema_admission(tree, make_client):
    from app.services.contracts import Unavailable

    _, _, path = selected(tree)
    path.write_bytes(b"{")  # both malformed JSON and wrong declared original size
    store = make_client(tree).app.state.content_store
    with pytest.raises(Unavailable) as failure:
        store.artifact(selected(tree)[1]["artifact"]["path"])
    assert failure.value.code == "integrity", "raw admission must precede parsing/schema cost"


def test_adversarial_fdopen_failure_closes_its_exact_descriptor(tree, make_client, monkeypatch):
    from app.services import content
    from app.services.contracts import Unavailable

    store = make_client(tree).app.state.content_store
    original_close, original_fstat = content.os.close, content.os.fstat
    primary = OSError("authored fdopen failure")
    owned = []

    def fail_fdopen(descriptor, *_args, **_kwargs):
        owned.append(descriptor)
        raise primary

    monkeypatch.setattr(content.os, "fdopen", fail_fdopen)
    try:
        with pytest.raises(Unavailable) as failure:
            store.index()
        assert failure.value.__cause__ is primary
        assert len(owned) == 1
        with pytest.raises(OSError):
            original_fstat(owned[0])
    finally:
        for descriptor in owned:
            try:
                original_close(descriptor)
            except OSError:
                pass


def test_adversarial_fdopen_primary_and_secondary_cleanup_are_retained(tree, make_client, monkeypatch):
    from app.services import content
    from app.services.contracts import Unavailable

    store = make_client(tree).app.state.content_store
    original_close = content.os.close
    primary, secondary = OSError("authored fdopen failure"), OSError("authored close failure")
    owned = []

    def fail_fdopen(descriptor, *_args, **_kwargs):
        owned.append(descriptor)
        raise primary

    def fail_close(descriptor):
        if descriptor in owned:
            raise secondary
        return original_close(descriptor)

    monkeypatch.setattr(content.os, "fdopen", fail_fdopen)
    monkeypatch.setattr(content.os, "close", fail_close)
    try:
        with pytest.raises(Unavailable) as failure:
            store.index()
        assert failure.value.__cause__ is primary
        assert failure.value.cleanup_errors == (secondary,)
        assert failure.value.cleanup_descriptor == owned[0]
    finally:
        for descriptor in owned:
            original_close(descriptor)


class AuthoredContentContract:
    """Explicit foreign/plural structural fixture; never scientific evidence."""

    def __init__(self, bindings, limits=None):
        from app.services.contracts import ContentLimits
        self.schemas = bindings
        self.limits = ContentLimits() if limits is None else limits

    def cases(self, index):
        from app.services.contracts import CasePointer
        return tuple(CasePointer(row["key"], row["document"]) for row in index["entries"])

    def artifacts(self, manifest):
        from app.services.contracts import ArtifactPointer
        return tuple(ArtifactPointer(row["path"], declared_bytes=int(row["bytes"]), sha256=row["sha256"])
                     for row in manifest["artifacts"])

    def validate_index(self, index):
        from app.services.contracts import require
        require(index["count"] == len(index["entries"]))
        require(index["selected"] in {row["key"] for row in index["entries"]})

    def validate_manifest(self, index, pointer, manifest):
        from app.services.contracts import require
        require(manifest["id"] == pointer.case_id)
        for row in manifest["artifacts"]:
            require(row["lane"] == row["gate"]["lane"])

    def validate_artifact(self, pointer, manifest, artifact):
        from app.services.contracts import require
        require(artifact["id"] == manifest["id"])

    def validate_readiness(self, readiness):
        from app.services.contracts import require
        require(bool(readiness["reason"]))


def authored_tree(tmp_path: Path):
    import hashlib
    from app.services.contracts import SchemaBinding

    root, schema_root = tmp_path / "authored-data", tmp_path / "authored-schemas"
    (root / "manifests").mkdir(parents=True)
    (root / "payloads").mkdir()
    schema_root.mkdir()
    entry = {"type": "object", "additionalProperties": False, "required": ["key", "document"],
             "properties": {"key": {"type": "string"}, "document": {"type": "string"}}}
    declaration = {"type": "object", "additionalProperties": False,
                   "required": ["path", "bytes", "sha256", "lane", "gate"], "properties": {
                       "path": {"type": "string"}, "bytes": {"type": "integer", "minimum": 1},
                       "sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"}, "lane": {"type": "string"},
                       "gate": {"type": "object", "additionalProperties": False, "required": ["lane"],
                                "properties": {"lane": {"type": "string"}}},
                   }}
    documents = {
        "index": {"type": "object", "additionalProperties": False, "required": ["count", "selected", "entries"],
                  "$defs": {"entry": entry}, "properties": {"count": {"type": "integer"},
                  "selected": {"type": "string"}, "entries": {"type": "array", "minItems": 1,
                  "items": {"$ref": "#/$defs/entry"}}}},
        "manifest": {"type": "object", "additionalProperties": False, "required": ["id", "artifacts"],
                     "$defs": {"declaration": declaration}, "properties": {"id": {"type": "string"},
                     "artifacts": {"type": "array", "minItems": 1, "items": {"$ref": "#/$defs/declaration"}}}},
        "artifact": {"type": "object", "additionalProperties": False, "required": ["id", "value"],
                     "properties": {"id": {"type": "string"}, "value": {"type": "number"}}},
        "readiness": {"type": "object", "additionalProperties": False, "required": ["state", "reason"],
                      "properties": {"state": {"enum": ["partial", "provider", "stale", "training", "missing", "available"]},
                                     "reason": {"type": "string"}}},
    }
    bindings = {}
    for role, schema in documents.items():
        schema["$id"] = "https://authored.invalid/" + role
        path = schema_root / (role + ".schema.json")
        write_json(path, schema)
        bindings[role] = SchemaBinding(path, "Foreign" + role.title())
    artifacts = []
    for name, value in (("a", 1.25), ("b", 2.5)):
        path = root / "payloads" / (name + ".json")
        write_json(path, {"id": "LOT_A", "value": value})
        raw = path.read_bytes()
        artifacts.append({"path": "payloads/" + name + ".json", "bytes": len(raw),
                          "sha256": hashlib.sha256(raw).hexdigest(), "lane": "authored",
                          "gate": {"lane": "authored"}})
    write_json(root / "manifests/index.json", {"count": 1, "selected": "LOT_A",
               "entries": [{"key": "LOT_A", "document": "manifests/LOT_A.json"}]})
    write_json(root / "manifests/LOT_A.json", {"id": "LOT_A", "artifacts": artifacts})
    write_json(root / "readiness.json", {"state": "partial", "reason": "Authored structural fixture only."})
    return root, AuthoredContentContract(bindings)


def explicit_client(root, contract):
    from app.config import Settings
    return TestClient(create_app(settings=Settings(data_dir=str(root)), contract=contract), raise_server_exceptions=False)


def test_adversarial_single_and_plural_adapters(tmp_path):
    root, contract = authored_tree(tmp_path)
    with explicit_client(root, contract) as client:
        index = client.get("/api/cases")
        assert index.status_code == 200 and index.json()["selected"] == "LOT_A"
        manifest_path = root / "manifests/LOT_A.json"
        manifest = read_json(manifest_path)
        response = client.get("/api/cases/LOT_A/manifest")
        assert response.status_code == 200 and response.json() == manifest
        for row in manifest["artifacts"]:
            response = client.get("/api/artifacts/" + row["path"])
            assert response.status_code == 200 and response.content == (root / row["path"]).read_bytes()
        manifest["artifact"] = manifest["artifacts"][0]
        write_json(manifest_path, manifest)
        assert_unavailable(client.get("/api/cases/LOT_A/manifest"))
        del manifest["artifact"]
        manifest["artifacts"][1]["gate"]["lane"] = "different"
        write_json(manifest_path, manifest)
        assert_unavailable(client.get("/api/cases/LOT_A/manifest"))


def test_adversarial_raw_sha_and_size_precede_parsing(tmp_path):
    from app.services.contracts import Unavailable
    root, contract = authored_tree(tmp_path)
    manifest_path = root / "manifests/LOT_A.json"
    manifest = read_json(manifest_path)
    path = root / manifest["artifacts"][0]["path"]
    with explicit_client(root, contract) as client:
        original = path.read_bytes()
        path.write_bytes(b"{" + b" " * (len(original) - 1))  # right size, wrong digest and JSON
        with pytest.raises(Unavailable) as failure:
            client.app.state.content_store.artifact("payloads/a.json")
        assert failure.value.code == "integrity"
        path.write_bytes(original)
        manifest["artifacts"][0]["bytes"] += 1
        write_json(manifest_path, manifest)
        assert_unavailable(client.get("/api/artifacts/payloads/a.json"))


def test_adversarial_index_and_document_identity(tmp_path):
    from copy import deepcopy
    root, contract = authored_tree(tmp_path)
    index_path = root / "manifests/index.json"
    index = read_json(index_path)
    with explicit_client(root, contract) as client:
        duplicate = deepcopy(index)
        duplicate["entries"].append(deepcopy(duplicate["entries"][0]))
        duplicate["count"] = 2
        write_json(index_path, duplicate)
        assert_unavailable(client.get("/api/cases"))
        write_json(index_path, index)
        path = root / "manifests/LOT_A.json"
        manifest = read_json(path)
        manifest["artifacts"][1] = deepcopy(manifest["artifacts"][0])
        write_json(path, manifest)
        assert_unavailable(client.get("/api/artifacts/payloads/a.json"))


@pytest.mark.parametrize("bound", ["inventory", "declarations", "artifact"])
def test_adversarial_read_and_inventory_bounds(tmp_path, bound):
    from app.services.contracts import ContentLimits
    root, contract = authored_tree(tmp_path)
    if bound == "inventory":
        limits = ContentLimits(inventory_bytes=(root / "manifests/LOT_A.json").stat().st_size - 1)
    elif bound == "declarations":
        limits = ContentLimits(declarations=1)
    else:
        limits = ContentLimits(artifact_bytes=(root / "payloads/a.json").stat().st_size - 1)
    contract.limits = limits
    with explicit_client(root, contract) as client:
        assert_unavailable(client.get("/api/artifacts/payloads/a.json"))


def test_adversarial_actual_read_port_is_bounded(tree, make_client, monkeypatch):
    from app.services import content
    client = make_client(tree)
    original = content.os.fdopen
    reads = []

    class ObservedStream:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def fileno(self):
            return self.wrapped.fileno()

        def read(self, bound):
            reads.append(bound)
            return self.wrapped.read(bound)

        def close(self):
            self.wrapped.close()

    monkeypatch.setattr(content.os, "fdopen", lambda *a, **kw: ObservedStream(original(*a, **kw)))
    assert client.get("/api/cases").status_code == 200
    assert reads == [client.app.state.content_store.limits.index_bytes + 1]


def test_adversarial_actual_validation_and_programmer_error_envelopes(tree, make_client):
    from app.routers.content import get_store
    client = make_client(tree)
    app = client.app

    def with_integer(probe: int):
        return app.state.content_store

    app.dependency_overrides[get_store] = with_integer
    response = client.get("/api/cases?probe=bad")
    assert response.status_code == 422 and response.json() == {"detail": "invalid request"}
    assert client.get("/api/cases?probe=1").status_code == 200

    def programmer_failure():
        raise RuntimeError("authored private failure " + str(tree))

    app.dependency_overrides[get_store] = programmer_failure
    response = client.get("/api/cases")
    assert response.status_code == 500 and response.json() == {"detail": "internal server error"}
    assert str(tree) not in response.text


def test_adversarial_scientific_states_are_not_promoted(tmp_path):
    root, contract = authored_tree(tmp_path)
    path = root / "readiness.json"
    with explicit_client(root, contract) as client:
        for state in ("partial", "provider", "stale", "training", "missing"):
            write_json(path, {"state": state, "reason": "Authored state, not scientific acceptance."})
            original = path.read_bytes()
            assert client.get("/health").status_code == 200
            response = client.get("/api/readiness")
            assert response.status_code == 200 and response.content == original
            assert path.read_bytes() == original


def mounted_operations(app):
    from fastapi.routing import iter_route_contexts
    return {(row.path_format, method) for row in iter_route_contexts(app.routes)
            for method in (row.methods or ())}


def assert_runtime_routes_match(app, document):
    expected = {(path, method.upper()) for path, operations in document["paths"].items() for method in operations}
    assert mounted_operations(app) == expected
    app.openapi_schema = None
    actual = app.openapi()
    assert {(p, m.upper()) for p, ops in actual["paths"].items() for m in ops} == expected
    for path, operations in document["paths"].items():
        assert actual["paths"][path]["get"]["operationId"] == operations["get"]["operationId"]


def metadata_validator(document, component):
    """Consume only actual embedded resources; any retrieval is forbidden."""
    from referencing import Registry, Resource
    from referencing.exceptions import NoSuchResource
    from referencing.jsonschema import DRAFT202012

    def deny_retrieval(uri):
        raise NoSuchResource(ref=uri)

    schemas = document["components"]["schemas"]
    resources = [(schema["$id"], Resource.from_contents(schema, default_specification=DRAFT202012))
                 for schema in schemas.values() if "$id" in schema]
    registry = Registry(retrieve=deny_retrieval).with_resources(resources).crawl()
    return Draft202012Validator({"$ref": schemas[component]["$id"]}, registry=registry)


def test_adversarial_openapi_route_and_response_parity(tree, make_client):
    from copy import deepcopy
    client = make_client(tree)
    document = read_json(ROOT / "docs/contracts/api.openapi.json")
    assert_runtime_routes_match(client.app, document)
    actual = client.app.openapi()
    for path, operations in actual["paths"].items():
        statuses = set(operations["get"]["responses"])
        assert {"200", "405", "422", "default"} <= statuses, path
        if path.startswith("/api/"):
            assert {"404", "503"} <= statuses
    index = client.get("/api/cases").json()
    validator = metadata_validator(actual, "CaseIndex")
    assert list(validator.iter_errors(index)) == []
    malformed = deepcopy(index)
    malformed["unexpected"] = True
    assert list(validator.iter_errors(malformed))
    changed = deepcopy(document)
    changed["paths"]["/api/cases"]["get"]["operationId"] = "wrong"
    with pytest.raises(AssertionError):
        assert_runtime_routes_match(client.app, changed)
    del changed["paths"]["/api/cases"]
    with pytest.raises(AssertionError):
        assert_runtime_routes_match(client.app, changed)
    client.app.add_api_route("/api/authored-extra", lambda: {"authored": True}, methods=["GET"])
    with pytest.raises(AssertionError):
        assert_runtime_routes_match(client.app, document)


def test_adversarial_foreign_contract_adapter_and_metadata(tmp_path):
    root, contract = authored_tree(tmp_path)
    with explicit_client(root, contract) as client:
        assert client.get("/api/cases").json() == read_json(root / "manifests/index.json")
        actual = client.app.openapi()
        assert "ForeignIndex" in actual["components"]["schemas"]
        assert "CaseIndex" not in actual["components"]["schemas"]
        validator = metadata_validator(actual, "ForeignManifest")
        value = client.get("/api/cases/LOT_A/manifest").json()
        assert list(validator.iter_errors(value)) == []
        value["artifacts"][0]["bytes"] = False
        assert list(validator.iter_errors(value))


def test_schema_metadata_preserves_literal_ref_and_id_data(tmp_path):
    schema = {"type": "object", "properties": {"payload": {"const": {"$id": "literal", "$ref": "literal"}}}}
    registry = foundation_registry(tmp_path, schema)
    result = registry.openapi_components()["AuthoredFixture"]
    assert result["properties"]["payload"]["const"] == {"$id": "literal", "$ref": "literal"}


def test_adversarial_noncallable_adapter_refuses_construction(tmp_path):
    from app.services.contracts import ConfigurationError
    root, contract = authored_tree(tmp_path)
    contract.validate_index = 42
    with pytest.raises(ConfigurationError):
        explicit_client(root, contract)


def test_adversarial_aggregate_inventory_and_case_count_are_independent(tmp_path):
    import hashlib
    from app.services.contracts import ContentLimits
    root, contract = authored_tree(tmp_path)
    index_path = root / "manifests/index.json"
    index = read_json(index_path)
    index["entries"].append({"key": "LOT_B", "document": "manifests/LOT_B.json"})
    index["count"] = 2
    write_json(index_path, index)
    artifact = root / "payloads/c.json"
    write_json(artifact, {"id": "LOT_B", "value": 4.5})
    raw = artifact.read_bytes()
    write_json(root / "manifests/LOT_B.json", {"id": "LOT_B", "artifacts": [{
        "path": "payloads/c.json", "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
        "lane": "authored", "gate": {"lane": "authored"},
    }]})
    with explicit_client(root, contract) as client:
        assert client.get("/api/artifacts/payloads/a.json").status_code == 200
    total = sum((root / row["document"]).stat().st_size for row in index["entries"])
    assert all((root / row["document"]).stat().st_size < total - 1 for row in index["entries"])
    contract.limits = ContentLimits(inventory_bytes=total - 1)
    with explicit_client(root, contract) as client:
        assert client.get("/api/cases").status_code == 200
        assert_unavailable(client.get("/api/artifacts/payloads/a.json"))
    contract.limits = ContentLimits(cases=1)
    with explicit_client(root, contract) as client:
        assert_unavailable(client.get("/api/cases"))


def test_adversarial_dynamic_schema_metadata_matches_runtime_refusal(tmp_path):
    import hashlib
    from app.services.contracts import SchemaBinding, Unavailable
    root, contract = authored_tree(tmp_path)
    directory = contract.schemas["artifact"].path.parent
    tree_path = directory / "tree.schema.json"
    write_json(tree_path, {"$id": "https://authored.invalid/tree", "$dynamicAnchor": "node", "type": "object",
               "properties": {"id": {"type": "string"}, "value": {"type": "number"},
                              "children": {"type": "array", "items": {"$dynamicRef": "#node"}}},
               "required": ["id", "value"]})
    write_json(contract.schemas["artifact"].path, {"$id": "https://authored.invalid/strict-tree",
               "$dynamicAnchor": "node", "$ref": "https://authored.invalid/tree", "unevaluatedProperties": False})
    contract.schemas["tree"] = SchemaBinding(tree_path, "AuthoredTree")
    with explicit_client(root, contract) as client:
        assert client.get("/api/artifacts/payloads/a.json").status_code == 200
        document = client.app.openapi()
        validator = metadata_validator(document, "ForeignArtifact")
        good = read_json(root / "payloads/a.json")
        assert list(validator.iter_errors(good)) == []
        good["children"] = [{"id": "LOT_A", "value": 5, "unexpected": True}]
        path = root / "payloads/a.json"
        write_json(path, good)
        manifest_path = root / "manifests/LOT_A.json"
        manifest = read_json(manifest_path)
        manifest["artifacts"][0].update(bytes=path.stat().st_size, sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        write_json(manifest_path, manifest)
        with pytest.raises(Unavailable) as failure:
            client.app.state.content_store.artifact("payloads/a.json")
        assert failure.value.code == "schema"
        assert list(validator.iter_errors(good)), "metadata must retain recursive dynamic-anchor refusal"


def test_adversarial_read_failure_retains_secondary_stream_cleanup(tree, make_client, monkeypatch):
    from app.services import content
    from app.services.contracts import Unavailable
    store = make_client(tree).app.state.content_store
    original = content.os.fdopen
    primary, secondary = OSError("authored read failure"), OSError("authored stream close failure")
    owned = []

    class FailedStream:
        def __init__(self, wrapped):
            self.wrapped = wrapped
            self.descriptor = wrapped.fileno()
            owned.append(self)

        def fileno(self):
            return self.descriptor

        def read(self, _bound):
            raise primary

        def close(self):
            raise secondary

    monkeypatch.setattr(content.os, "fdopen", lambda *a, **kw: FailedStream(original(*a, **kw)))
    try:
        with pytest.raises(Unavailable) as failure:
            store.index()
        assert failure.value.__cause__ is primary
        assert failure.value.cleanup_errors == (secondary,)
        assert failure.value.cleanup_descriptor == owned[0].descriptor
    finally:
        for stream in owned:
            stream.wrapped.close()


def test_identity_and_gzip_both_preserve_original_readiness_bytes(tree, make_client):
    original = (tree / "readiness.json").read_bytes()
    assert len(original) > 1024, "the actual provider covers the compression boundary"
    client = make_client(tree)
    plain = client.get("/api/readiness", headers={"Accept-Encoding": "identity"})
    compressed = client.get("/api/readiness", headers={"Accept-Encoding": "gzip"})
    assert plain.status_code == compressed.status_code == 200
    assert plain.content == compressed.content == original
    assert "content-encoding" not in plain.headers
    assert compressed.headers["content-encoding"] == "gzip"


def test_adversarial_nested_resource_identity_collision_refuses_construction(tmp_path):
    from app.services.contracts import ConfigurationError, Unavailable
    schema = {"$id": "https://authored.invalid/parent", "$defs": {
        "a": {"$id": "nested", "type": "integer"},
        "b": {"$id": "nested", "type": "string"},
    }, "$ref": "nested"}
    with pytest.raises(ConfigurationError):
        foundation_registry(tmp_path, schema)
    schema["$defs"]["b"]["$id"] = "other"
    registry = foundation_registry(tmp_path, schema)
    registry.validate("artifact", 4)
    with pytest.raises(Unavailable):
        registry.validate("artifact", "wrong")
    components = registry.openapi_components()
    validator = metadata_validator({"components": {"schemas": components}}, "AuthoredFixture")
    assert list(validator.iter_errors(4)) == []
    assert list(validator.iter_errors("wrong"))


def test_cross_resource_pointer_and_named_anchor_survive_metadata_export(tmp_path):
    from app.services.contracts import SchemaBinding, SchemaRegistry, Unavailable
    main_path, shared_path = tmp_path / "main.json", tmp_path / "shared.json"
    write_json(shared_path, {"$id": "https://authored.invalid/shared", "$defs": {
        "count": {"type": "integer", "minimum": 0}}})
    write_json(main_path, {"$id": "https://authored.invalid/main", "type": "object",
        "required": ["n", "child"], "properties": {
            "n": {"$ref": "shared#/$defs/count"}, "child": {"$ref": "child#named"}},
        "$defs": {"child": {"$id": "child", "$anchor": "named", "type": "object",
            "required": ["count"], "properties": {"count": {"$ref": "shared#/$defs/count"}}}}})
    bindings = dict.fromkeys(("index", "manifest", "artifact", "readiness"), SchemaBinding(main_path, "Main"))
    bindings["shared"] = SchemaBinding(shared_path, "Shared")
    registry = SchemaRegistry(bindings)
    components = registry.openapi_components()
    validator = metadata_validator({"components": {"schemas": components}}, "Main")
    good = {"n": 1, "child": {"count": 2}}
    registry.validate("artifact", good)
    assert list(validator.iter_errors(good)) == []
    for bad in ({"n": False, "child": {"count": 2}}, {"n": 1, "child": {"count": -1}}):
        with pytest.raises(Unavailable):
            registry.validate("artifact", bad)
        assert list(validator.iter_errors(bad))
    child = components["Main"]["$defs"]["child"]
    assert child["$anchor"] == "named" and "/resource/" in child["$id"]
    assert components["Main"]["properties"]["child"]["$ref"].endswith("#named")
    assert child["properties"]["count"]["$ref"].endswith("#/$defs/count")


def test_identical_schema_sources_under_different_roots_have_identical_metadata(tmp_path):
    left_root, left_contract = authored_tree(tmp_path / "left")
    right_root, right_contract = authored_tree(tmp_path / "right")
    # Include a resource without an authored ID, so an internal file alias is
    # genuinely present in runtime admission but must never enter metadata.
    for contract in (left_contract, right_contract):
        schema = read_json(contract.schemas["index"].path)
        del schema["$id"]
        write_json(contract.schemas["index"].path, schema)
    with explicit_client(left_root, left_contract) as left, explicit_client(right_root, right_contract) as right:
        assert left.get("/api/cases").status_code == right.get("/api/cases").status_code == 200
        left_document, right_document = left.app.openapi(), right.app.openapi()
        assert left_document == right_document
        encoded = json.dumps(left_document)
        assert str(tmp_path) not in encoded and "authored-schemas" not in encoded


def numeric_dialect_registry(tmp_path, boundary, integer_rule=None):
    """Actual local root, nested-resource or reference-resource admission."""
    from copy import deepcopy
    from app.services.contracts import SchemaBinding, SchemaRegistry
    dialect = "https://json-schema.org/draft/2020-12/schema"
    numeric = {"$schema": dialect, "$id": "https://numeric.invalid/inner", "type": "object",
               "required": ["n", "i"], "additionalProperties": False, "properties": {
                   "n": {"type": "number"}, "i": deepcopy(integer_rule or {"type": "integer"})}}
    path = tmp_path / "numeric.json"
    bindings = {}
    if boundary == "root":
        schema = numeric
    else:
        schema = {"$id": "https://numeric.invalid/root", "type": "object", "required": ["payload"],
                  "additionalProperties": False, "properties": {"payload": numeric}}
        if boundary == "ref":
            referred = tmp_path / "referred.json"
            write_json(referred, numeric)
            schema["properties"]["payload"] = {"$ref": numeric["$id"]}
            bindings["referred"] = SchemaBinding(referred, "NumericReferenced")
    write_json(path, schema)
    bindings.update(dict.fromkeys(("index", "manifest", "artifact", "readiness"), SchemaBinding(path, "NumericFixture")))
    return SchemaRegistry(bindings)


def numeric_dialect_value(boundary, integer, number=1e300):
    value = {"n": number, "i": integer}
    return value if boundary == "root" else {"payload": value}


@pytest.mark.parametrize("boundary", ["root", "nested", "ref"])
@pytest.mark.parametrize("unsafe", [9007199254740992.0, 1e300])
def test_explicit_dialect_integer_fields_refuse_unsafe_floats(tmp_path, boundary, unsafe):
    from app.services.contracts import Unavailable
    registry = numeric_dialect_registry(tmp_path, boundary)
    with pytest.raises(Unavailable):
        registry.validate("artifact", numeric_dialect_value(boundary, unsafe))


@pytest.mark.parametrize("boundary", ["root", "nested", "ref"])
def test_explicit_dialect_keeps_finite_number_and_safe_integer_positives(tmp_path, boundary):
    from app.services.contracts import Unavailable
    registry = numeric_dialect_registry(tmp_path, boundary)
    for number in (9007199254740992.0, 1e300):
        registry.validate("artifact", numeric_dialect_value(boundary, 1.0, number))
    with pytest.raises(Unavailable):
        registry.validate("artifact", numeric_dialect_value(boundary, True))


@pytest.mark.parametrize("boundary", ["root", "nested", "ref"])
@pytest.mark.parametrize("rule,positive", [
    ({"type": ["integer", "null"]}, None),
    ({"anyOf": [{"type": "integer"}, {"type": "string"}]}, "valid"),
    ({"oneOf": [{"type": "integer"}, {"type": "string"}]}, "valid"),
    ({"allOf": [{"type": "integer"}, {"minimum": 0}]}, 1.0),
])
def test_explicit_dialect_integer_only_unions_and_combinators_keep_policy(tmp_path, boundary, rule, positive):
    from app.services.contracts import Unavailable
    registry = numeric_dialect_registry(tmp_path, boundary, rule)
    registry.validate("artifact", numeric_dialect_value(boundary, positive))
    with pytest.raises(Unavailable):
        registry.validate("artifact", numeric_dialect_value(boundary, 9007199254740992.0))


@pytest.mark.parametrize("boundary", ["root", "nested", "ref"])
@pytest.mark.parametrize("rule", [
    {"type": ["integer", "number"]},
    {"not": {"type": "integer"}},
    {"if": {"type": "integer"}, "then": {"maximum": 10}, "else": {"type": "number"}},
])
def test_explicit_dialect_generic_number_negation_and_conditionals_keep_policy(tmp_path, boundary, rule):
    registry = numeric_dialect_registry(tmp_path, boundary, rule)
    for number in (9007199254740992.0, 1e300):
        registry.validate("artifact", numeric_dialect_value(boundary, number, number))


def test_metadata_integer_policy_matches_actual_implicit_runtime(tmp_path):
    from app.services.contracts import Unavailable
    registry = foundation_registry(tmp_path, {"type": "object", "properties": {
        "i": {"type": "integer"}, "n": {"type": "number"}}, "required": ["i", "n"]})
    components = registry.openapi_components()
    validator = metadata_validator({"components": {"schemas": components}}, "AuthoredFixture")
    valid = {"i": 1.0, "n": 1e300}
    registry.validate("artifact", valid)
    assert list(validator.iter_errors(valid)) == []
    unsafe = {"i": 9007199254740992.0, "n": 1e300}
    with pytest.raises(Unavailable):
        registry.validate("artifact", unsafe)
    assert list(validator.iter_errors(unsafe)), "metadata must express the actual safe-integer field policy"


@pytest.mark.parametrize("boundary", ["root", "nested", "ref"])
def test_integer_dialect_both_safe_boundaries_and_adjacent_unsafe_floats(tmp_path, boundary):
    from app.services.contracts import MAX_INTEGER, Unavailable
    registry = numeric_dialect_registry(tmp_path, boundary)
    for safe in (-MAX_INTEGER, MAX_INTEGER, -float(MAX_INTEGER), float(MAX_INTEGER), -0.0, 1.0):
        registry.validate("artifact", numeric_dialect_value(boundary, safe))
    for unsafe in (-9007199254740992.0, 9007199254740992.0, -1e300, 1e300):
        with pytest.raises(Unavailable):
            registry.validate("artifact", numeric_dialect_value(boundary, unsafe))


@pytest.mark.parametrize("boundary", ["root", "nested", "ref"])
@pytest.mark.parametrize("rule,accepts_unsafe", [
    ({"type": "integer"}, False),
    ({"type": ["integer", "null"]}, False),
    ({"type": ["integer", "number"]}, True),
    ({"not": {"type": "integer"}}, True),
    ({"if": {"type": "integer"}, "then": {"maximum": 10}, "else": {"type": "number"}}, True),
])
def test_effective_metadata_integer_union_not_and_if_match_policy(tmp_path, boundary, rule, accepts_unsafe):
    from app.services.contracts import Unavailable
    registry = numeric_dialect_registry(tmp_path, boundary, rule)
    validator = metadata_validator({"components": {"schemas": registry.openapi_components()}}, "NumericFixture")
    for number in (-9007199254740992.0, 9007199254740992.0, -1e300, 1e300):
        value = numeric_dialect_value(boundary, number)
        if accepts_unsafe:
            registry.validate("artifact", value)
            assert list(validator.iter_errors(value)) == []
        else:
            with pytest.raises(Unavailable):
                registry.validate("artifact", value)
            assert list(validator.iter_errors(value))


def declared_dialect_registry(tmp_path, boundary, dialect):
    from app.services.contracts import SchemaRegistry
    initial = numeric_dialect_registry(tmp_path, boundary)
    path = initial.bindings["referred" if boundary == "ref" else "artifact"].path
    schema = read_json(path)
    node = schema["properties"]["payload"] if boundary == "nested" else schema
    if dialect is None:
        del node["$schema"]
    else:
        node["$schema"] = dialect
    write_json(path, schema)
    return SchemaRegistry(initial.bindings)


@pytest.mark.parametrize("boundary", ["root", "nested", "ref"])
@pytest.mark.parametrize("dialect", [None, "https://json-schema.org/draft/2020-12/schema",
                                     "https://json-schema.org/draft/2020-12/schema#"])
def test_only_default_or_exact_2020_dialects_are_accepted(tmp_path, boundary, dialect):
    from app.services.contracts import Unavailable
    registry = declared_dialect_registry(tmp_path, boundary, dialect)
    registry.validate("artifact", numeric_dialect_value(boundary, 1.0))
    with pytest.raises(Unavailable):
        registry.validate("artifact", numeric_dialect_value(boundary, 9007199254740992.0))


@pytest.mark.parametrize("boundary", ["root", "nested", "ref"])
@pytest.mark.parametrize("dialect", [
    "http://json-schema.org/draft-07/schema#", "https://json-schema.org/draft/2019-09/schema",
    "https://json-schema.org/draft/2020-12/schema##", "https://json-schema.org/draft/2020-12/schema#anchor",
    "https://unregistered.invalid/dialect",
])
def test_other_declared_dialects_refuse_construction(tmp_path, boundary, dialect):
    from app.services.contracts import ConfigurationError
    with pytest.raises(ConfigurationError):
        declared_dialect_registry(tmp_path, boundary, dialect)


def test_effective_facets_keep_raw_views_literal_data_and_existing_pointer_indices(tmp_path):
    from copy import deepcopy
    from app.services.contracts import MAX_INTEGER, Unavailable
    literal = {"$schema": "https://literal.invalid/not-a-dialect", "$id": "literal", "$ref": "literal",
               "type": "integer", "allOf": [{"type": "integer"}]}
    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema", "type": "object", "$defs": {
        "bounded": {"type": "integer", "allOf": [{"minimum": 0}, {"maximum": 10}]}},
        "properties": {"i": {"$ref": "#/$defs/bounded"}, "oldPointer": {"$ref": "#/$defs/bounded/allOf/1"},
                       "literal": {"const": literal}}, "required": ["i", "oldPointer", "literal"]}
    original = deepcopy(schema)
    registry = foundation_registry(tmp_path, schema)
    source_raw = (tmp_path / "authored.schema.json").read_bytes()
    assert registry.schema("artifact") == original
    view = registry.schema("artifact")
    view["$defs"]["bounded"]["type"] = "number"
    assert registry.schema("artifact") == original
    value = {"i": 3.0, "oldPointer": 2.5, "literal": literal}
    registry.validate("artifact", value)
    with pytest.raises(Unavailable):
        registry.validate("artifact", {**value, "oldPointer": 11})
    metadata = registry.openapi_components()
    bounded = metadata["AuthoredFixture"]["$defs"]["bounded"]
    assert bounded["allOf"][:2] == original["$defs"]["bounded"]["allOf"]
    assert bounded["allOf"][2:] == [{"minimum": -MAX_INTEGER, "maximum": MAX_INTEGER}]
    assert metadata["AuthoredFixture"]["properties"]["literal"]["const"] == literal
    assert (tmp_path / "authored.schema.json").read_bytes() == source_raw
    assert list(metadata_validator({"components": {"schemas": metadata}}, "AuthoredFixture").iter_errors(value)) == []
