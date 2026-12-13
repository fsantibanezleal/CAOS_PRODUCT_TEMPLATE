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



def _coverage_role(root, role):
    """Actual foreign-adapter role path, route and store method."""
    return {
        "index": (root / "manifests/index.json", "/api/cases", "index", ()),
        "manifest": (root / "manifests/LOT_A.json", "/api/cases/LOT_A/manifest", "manifest", ("LOT_A",)),
        "artifact": (root / "payloads/a.json", "/api/artifacts/payloads/a.json", "artifact", ("payloads/a.json",)),
        "readiness": (root / "readiness.json", "/api/readiness", "readiness", ()),
    }[role]


def _coverage_write_role(root, role, raw):
    """Keep real authored artifact integrity coherent to reach the intended fault."""
    import hashlib
    path = _coverage_role(root, role)[0]
    path.write_bytes(raw)
    if role == "artifact":
        manifest_path = root / "manifests/LOT_A.json"
        manifest = read_json(manifest_path)
        manifest["artifacts"][0].update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
        write_json(manifest_path, manifest)


@pytest.mark.parametrize("role", ("index", "manifest", "artifact", "readiness"))
@pytest.mark.parametrize("fault", ("extra", "missing", "wrong-type", "schema-json", "schema-keyword", "schema-reference"))
def test_adversarial_schema_and_adapter_admission(tmp_path, monkeypatch, role, fault):
    from copy import deepcopy
    import http.client
    import socket
    import urllib.request
    from app.config import Settings
    from app.services.contracts import ConfigurationError, Unavailable

    root, contract = authored_tree(tmp_path)
    path, url, method, arguments = _coverage_role(root, role)
    with explicit_client(root, contract) as client:
        assert client.get(url).status_code == 200
        store = client.app.state.content_store
        if not fault.startswith("schema-"):
            value = deepcopy(read_json(path))
            field = {"index": "count", "manifest": "id", "artifact": "value", "readiness": "state"}[role]
            if fault == "extra":
                value["unregistered"] = True
            elif fault == "missing":
                del value[field]
            else:
                value[field] = []
            _coverage_write_role(root, role, (json.dumps(value) + "\n").encode())
            with pytest.raises(Unavailable) as failure:
                getattr(store, method)(*arguments)
            assert failure.value.code == "schema"
            assert_unavailable(client.get(url))
            return

    schema_path = contract.schemas[role].path
    if fault == "schema-json":
        schema_path.write_bytes(b"{")
    else:
        schema = read_json(schema_path)
        if fault == "schema-keyword":
            schema["type"] = 17
        else:
            schema = {"$id": schema["$id"], "$ref": "https://unregistered.invalid/no-schema"}
        write_json(schema_path, schema)
    attempts = []

    def no_retrieval(*_args, **_kwargs):
        attempts.append(True)
        raise AssertionError("configuration must not retrieve a network schema")

    with monkeypatch.context() as ports:
        ports.setattr(socket, "create_connection", no_retrieval)
        ports.setattr(urllib.request, "urlopen", no_retrieval)
        ports.setattr(http.client.HTTPConnection, "connect", no_retrieval)
        with pytest.raises(ConfigurationError):
            create_app(settings=Settings(data_dir=str(root)), contract=contract)
    assert attempts == []


def test_adversarial_numeric_and_json_domain(tmp_path):
    from app.services.contracts import MAX_INTEGER, Unavailable, decode_json, validate_json_domain

    registry = foundation_registry(tmp_path, {"type": "object", "required": ["i", "n"],
        "additionalProperties": False, "properties": {"i": {"type": "integer"}, "n": {"type": "number"}}})
    for token in (str(-MAX_INTEGER).encode(), str(MAX_INTEGER).encode()):
        assert type(decode_json(token)) is int
        registry.validate("artifact", {"i": decode_json(token), "n": 0.125})
    for token in (b"0.125", b"9007199254740992.0", b"1e300"):
        value = decode_json(token)
        assert type(value) is float
        registry.validate("artifact", {"i": 1.0, "n": value})
    for wrong in (True, 1.5, -9007199254740992.0, 9007199254740992.0, 1e300):
        with pytest.raises(Unavailable) as failure:
            registry.validate("artifact", {"i": wrong, "n": 1e300})
        assert failure.value.code == "schema"
    for raw in (b"9007199254740992", b"-9007199254740992", b"\xff", b"\xef\xbb\xbf{}",
                b'{"x":1,"\\u0078":2}', b"NaN", b"Infinity", b"-Infinity", b"1e309",
                b'{"value":"\\ud800"}', b'{"\\udfff":0}'):
        with pytest.raises(Unavailable) as failure:
            decode_json(raw)
        assert failure.value.code == "json"
    assert decode_json(b"[" * 128 + b"0" + b"]" * 128) is not None
    with pytest.raises(Unavailable):
        decode_json(b"[" * 129 + b"0" + b"]" * 129)
    cycle = []
    cycle.append(cycle)
    with pytest.raises(Unavailable):
        validate_json_domain(cycle)


def test_adversarial_portable_paths_and_redirects(tmp_path, monkeypatch):
    from copy import deepcopy
    from types import SimpleNamespace
    from app.services import content
    from app.services.contracts import NotFound, Unavailable

    root, contract = authored_tree(tmp_path)
    with explicit_client(root, contract) as client:
        store = client.app.state.content_store
        assert client.get("/api/artifacts/payloads/a.json").status_code == 200
        opened, original_open = [], content.os.open

        def observe_open(path, *args, **kwargs):
            opened.append(Path(path))
            return original_open(path, *args, **kwargs)

        with monkeypatch.context() as ports:
            ports.setattr(content.os, "open", observe_open)
            for relative in ("", "../outside.json", "payloads/../a.json", "/absolute.json", "Z:/escape.json",
                             "payloads\\a.json", "payloads/%2e.json", "payloads/%252e.json", "NUL.json",
                             "con/item.json", "payloads/a..", "payloads/a.json ", "payloads/a.txt",
                             "payloads//a.json", "payloads/./a.json", "payloads/a\x00.json"):
                opened.clear()
                with pytest.raises(NotFound):
                    store.artifact(relative)
                assert opened == [], relative
        index_path = root / "manifests/index.json"
        baseline = read_json(index_path)
        for alias in ("case-id", "manifest-path"):
            candidate = deepcopy(baseline)
            candidate["count"] = 2
            candidate["entries"].append({"key": "lot_a" if alias == "case-id" else "LOT_B",
                                         "document": "manifests/other.json" if alias == "case-id" else "manifests/lot_a.json"})
            store.registry.validate("index", candidate)
            write_json(index_path, candidate)
            with pytest.raises(Unavailable) as failure:
                store.index()
            assert failure.value.code == "inventory"
            write_json(index_path, baseline)
            assert client.get("/api/cases").status_code == 200
        for redirect in (root / "payloads", root / "payloads/a.json"):
            original_lstat, flagged = Path.lstat, []

            def observe_lstat(path, *args, **kwargs):
                info = original_lstat(path, *args, **kwargs)
                if path == redirect:
                    flagged.append(path)
                    values = {name: getattr(info, name) for name in dir(info) if name.startswith("st_")}
                    values["st_file_attributes"] = getattr(info, "st_file_attributes", 0) | 0x400
                    return SimpleNamespace(**values)
                return info

            opened.clear()
            with monkeypatch.context() as ports:
                ports.setattr(Path, "lstat", observe_lstat)
                ports.setattr(content.os, "open", observe_open)
                with pytest.raises(Unavailable) as failure:
                    store.artifact("payloads/a.json")
                assert failure.value.code == "path"
            assert flagged and root / "payloads/a.json" not in opened
            assert client.get("/api/artifacts/payloads/a.json").status_code == 200


@pytest.mark.parametrize("role", ("index", "manifest", "artifact", "readiness"))
@pytest.mark.parametrize("fault", ("missing", "read-error", "json", "schema", "changed"))
def test_adversarial_missing_corrupt_and_changed_documents(tmp_path, monkeypatch, role, fault):
    from app.services import content
    from app.services.contracts import Unavailable

    root, contract = authored_tree(tmp_path)
    path, url, method, arguments = _coverage_role(root, role)
    with explicit_client(root, contract) as client:
        store = client.app.state.content_store
        assert client.get(url).status_code == 200
        baseline_raw = path.read_bytes()
        expected = {"missing": "missing", "read-error": "io", "json": "json", "schema": "schema", "changed": "changed"}[fault]
        primary = PermissionError("authored private read refusal " + str(path))
        requested, streams, mutations = [], [], []
        original_open, original_fdopen = content.os.open, content.os.fdopen
        selected_descriptors = set()

        def observe_open(target, *args, **kwargs):
            if Path(target) == path:
                requested.append(path)
                if fault == "read-error":
                    raise primary
            descriptor = original_open(target, *args, **kwargs)
            if Path(target) == path:
                selected_descriptors.add(descriptor)
            return descriptor

        class ChangedStream:
            def __init__(self, wrapped):
                self.wrapped, self.descriptor, self.closes = wrapped, wrapped.fileno(), 0
                streams.append(self)

            def fileno(self):
                return self.descriptor

            def read(self, bound):
                raw = self.wrapped.read(bound)
                with path.open("ab") as output:
                    output.write(b" ")
                mutations.append(bound)
                return raw

            def close(self):
                self.closes += 1
                try:
                    self.wrapped.close()
                finally:
                    selected_descriptors.discard(self.descriptor)

        def observe_fdopen(descriptor, *args, **kwargs):
            stream = original_fdopen(descriptor, *args, **kwargs)
            return ChangedStream(stream) if descriptor in selected_descriptors else stream

        if fault == "missing":
            path.unlink()
        elif fault == "json":
            _coverage_write_role(root, role, b"{")
        elif fault == "schema":
            _coverage_write_role(root, role, b'{"unregistered":true}')
        with monkeypatch.context() as ports:
            if fault in ("read-error", "changed"):
                ports.setattr(content.os, "open", observe_open)
            if fault == "changed":
                ports.setattr(content.os, "fdopen", observe_fdopen)
            with pytest.raises(Unavailable) as failure:
                getattr(store, method)(*arguments)
            assert failure.value.code == expected
            if fault == "read-error":
                assert failure.value.__cause__ is primary
            if fault == "changed":
                path.write_bytes(baseline_raw)
            response = client.get(url)
            assert_unavailable(response)
            assert str(path) not in response.text and "authored private" not in response.text
        if fault == "read-error":
            assert requested == [path, path]
        if fault == "changed":
            assert len(mutations) == len(streams) == 2
            assert all(stream.closes == 1 and stream.wrapped.closed for stream in streams)
            assert selected_descriptors == set()


def test_adversarial_corrupt_inventory_propagation(bake):
    from app.config import Settings

    index = read_json(bake / "manifests/index.json")
    assert len(index["cases"]) == 5
    broken, healthy = index["cases"][:2]
    broken_path = bake / broken["manifest_path"]
    broken_raw = broken_path.read_bytes()
    healthy_path = read_json(bake / healthy["manifest_path"])["artifact"]["path"]
    known, unknown = "/api/artifacts/" + healthy_path, "/api/artifacts/unindexed/unknown.json"
    with TestClient(create_app(settings=Settings(data_dir=str(bake))), raise_server_exceptions=False) as client:
        assert client.get(known).status_code == 200 and client.get(unknown).status_code == 404
        broken_path.write_bytes(b"{")
        assert client.get("/api/cases").status_code == 200
        assert client.get(f"/api/cases/{healthy['case_id']}/manifest").status_code == 200
        assert client.get("/api/readiness").status_code == 200
        assert_unavailable(client.get(known))
        assert_unavailable(client.get(unknown))
        broken_path.write_bytes(broken_raw)
        assert client.get(known).status_code == 200 and client.get(unknown).status_code == 404
        (bake / healthy_path).unlink()
        assert_unavailable(client.get(known))



def test_adversarial_raw_byte_integrity(tmp_path, bake, monkeypatch):
    import hashlib
    from app.config import Settings
    from app.services import content
    from app.services.contracts import Unavailable

    root, contract = authored_tree(tmp_path)
    path = root / "payloads/a.json"
    manifest_path = root / "manifests/LOT_A.json"
    with explicit_client(root, contract) as client:
        raw = path.read_bytes()
        assert client.get("/api/artifacts/payloads/a.json").content == raw
        value = read_json(path)
        reordered = (json.dumps({"value": value["value"], "id": value["id"]}) + "\n").encode()
        assert reordered != raw and len(reordered) == len(raw) and json.loads(reordered) == value
        path.write_bytes(reordered)
        with pytest.raises(Unavailable) as failure:
            client.app.state.content_store.artifact("payloads/a.json")
        assert failure.value.code == "integrity"
        assert_unavailable(client.get("/api/artifacts/payloads/a.json"))
        manifest = read_json(manifest_path)
        manifest["artifacts"][0]["sha256"] = hashlib.sha256(reordered).hexdigest()
        write_json(manifest_path, manifest)
        assert client.get("/api/artifacts/payloads/a.json").content == reordered
        original_open, original_fdopen, original_fstat = content.os.open, content.os.fdopen, content.os.fstat
        selected_descriptors, reads, stats, streams = set(), [], [], []

        def observe_open(target, *args, **kwargs):
            descriptor = original_open(target, *args, **kwargs)
            if Path(target) == path:
                selected_descriptors.add(descriptor)
            return descriptor

        def observe_fstat(descriptor):
            info = original_fstat(descriptor)
            if descriptor in selected_descriptors:
                stats.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
            return info

        class ObservedStream:
            def __init__(self, wrapped):
                self.wrapped, self.descriptor, self.closes = wrapped, wrapped.fileno(), 0
                streams.append(self)

            def fileno(self):
                return self.descriptor

            def read(self, bound):
                reads.append(bound)
                return self.wrapped.read(bound)

            def close(self):
                self.closes += 1
                try:
                    self.wrapped.close()
                finally:
                    selected_descriptors.discard(self.descriptor)

        def observe_fdopen(descriptor, *args, **kwargs):
            stream = original_fdopen(descriptor, *args, **kwargs)
            return ObservedStream(stream) if descriptor in selected_descriptors else stream

        with monkeypatch.context() as ports:
            ports.setattr(content.os, "open", observe_open)
            ports.setattr(content.os, "fdopen", observe_fdopen)
            ports.setattr(content.os, "fstat", observe_fstat)
            response = client.get("/api/artifacts/payloads/a.json", headers={"Accept-Encoding": "identity"})
        assert response.status_code == 200 and response.content == reordered
        assert reads == [contract.limits.artifact_bytes + 1]
        assert len(stats) == 2 and stats[0] == stats[1]
        assert len(streams) == 1 and streams[0].closes == 1 and streams[0].wrapped.closed
        assert selected_descriptors == set()
        assert hashlib.sha256(response.content).hexdigest() == manifest["artifacts"][0]["sha256"]
    with TestClient(create_app(settings=Settings(data_dir=str(bake))), raise_server_exceptions=False) as client:
        manifest = read_json(selected(bake)[0])
        pointer = client.app.state.content_store.contract.artifacts(manifest)[0]
        assert pointer.sha256 is None, "manifest4 defines size-only integrity"
        stored = selected(bake)[2].read_bytes()
        plain = client.get(artifact_request(bake), headers={"Accept-Encoding": "identity"})
        compressed = client.get(artifact_request(bake), headers={"Accept-Encoding": "gzip"})
        assert plain.status_code == compressed.status_code == 200
        assert len(stored) > 1024 and compressed.headers["content-encoding"] == "gzip"
        assert "content-encoding" not in plain.headers
        assert plain.content == compressed.content == stored


def _coverage_response_schema(document, path, status, value):
    """Validate the real status against its own operation's actual schema."""
    responses = document["paths"][path]["get"]["responses"]
    response = responses[str(status)] if str(status) in responses else responses["default"]
    reference = response["content"]["application/json"]["schema"]["$ref"]
    component = reference.rsplit("/", 1)[1]
    schema = document["components"]["schemas"][component]
    validator = metadata_validator(document, component) if "$id" in schema else Draft202012Validator(schema)
    assert list(validator.iter_errors(value)) == [], (path, status, value)


def test_adversarial_all_status_envelopes(bake, tmp_path):
    from app.config import Settings
    from app.routers.content import get_store

    app = create_app(settings=Settings(data_dir=str(bake)))
    entry = read_json(bake / "manifests/index.json")["cases"][0]
    manifest = read_json(bake / entry["manifest_path"])
    document = app.openapi()
    assert mounted_operations(app) == {(path, "GET") for path in document["paths"]}
    assert len(document["paths"]) == 6
    routes = {path: path.replace("{case_id}", entry["case_id"]).replace("{rel_path}", manifest["artifact"]["path"])
              for path in document["paths"]}
    with TestClient(app, raise_server_exceptions=False) as client:
        for schema_path, url in routes.items():
            good = client.get(url)
            assert good.status_code == 200
            _coverage_response_schema(document, schema_path, 200, good.json())
            for method in ("POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE"):
                response = client.request(method, url)
                assert response.status_code == 405 and response.headers["allow"] == "GET"
                if method == "HEAD":
                    assert response.content == b""
                    assert response.headers["content-type"].startswith("application/json")
                else:
                    assert response.json() == {"detail": "Method Not Allowed"}
                    _coverage_response_schema(document, schema_path, 405, response.json())
        for url in ("/docs", "/redoc", "/openapi.json", "/api/cases/", "/not-a-route"):
            response = client.get(url, follow_redirects=False)
            assert response.status_code == 404 and response.json() == {"detail": "Not Found"}
            assert component_errors("NotFoundBody", response.json()) == []
        response = client.get("/api/cases/unknown/manifest")
        assert response.status_code == 404 and response.json() == {"detail": "unknown case"}
        _coverage_response_schema(document, "/api/cases/{case_id}/manifest", 404, response.json())
        response = client.options("/api/cases", headers={"Origin": "https://authored.invalid",
                                  "Access-Control-Request-Method": "GET"})
        assert response.status_code == 405 and "access-control-allow-origin" not in response.headers
        response = client.get("/api/artifacts/" + manifest["artifact"]["path"],
                              params={"unregistered": "value"}, headers={"Range": "bytes=0-3", "Accept-Encoding": "identity"})
        assert response.status_code == 200 and "content-range" not in response.headers
        assert response.content == (bake / manifest["artifact"]["path"]).read_bytes()

        def integer_dependency(probe: int):
            return app.state.content_store

        app.dependency_overrides[get_store] = integer_dependency
        try:
            assert client.get("/api/cases?probe=1").status_code == 200
            response = client.get("/api/cases?probe=not-an-integer")
            assert response.status_code == 422 and response.json() == {"detail": "invalid request"}
            _coverage_response_schema(document, "/api/cases", 422, response.json())

            def programmer_failure():
                raise RuntimeError("authored private path " + str(bake))

            app.dependency_overrides[get_store] = programmer_failure
            response = client.get("/api/cases")
            assert response.status_code == 500 and response.json() == {"detail": "internal server error"}
            assert str(bake) not in response.text and "authored private" not in response.text
            _coverage_response_schema(document, "/api/cases", 500, response.json())
        finally:
            app.dependency_overrides.clear()
    empty = tmp_path / "empty-root"
    empty.mkdir()
    with TestClient(create_app(settings=Settings(data_dir=str(empty))), raise_server_exceptions=False) as client:
        for schema_path, url in routes.items():
            if schema_path.startswith("/api/"):
                response = client.get(url)
                assert_unavailable(response)
                _coverage_response_schema(document, schema_path, 503, response.json())


@pytest.mark.parametrize("provider", ("bake", "provider", "plural"))
def test_adversarial_provider_bake_and_plural_swaps(tmp_path, bake, tree, provider):
    import hashlib
    from app.config import Settings

    if provider == "plural":
        root, contract = authored_tree(tmp_path)
        app = create_app(settings=Settings(data_dir=str(root)), contract=contract)
    else:
        root = bake if provider == "bake" else tree
        app = create_app(settings=Settings(data_dir=str(root)))
    store, adapter = app.state.content_store, app.state.content_store.contract
    with TestClient(app, raise_server_exceptions=False) as client:
        index = store.index()
        pointers = adapter.cases(index.value)
        assert len(pointers) == (5 if provider == "bake" else 1)
        assert client.get("/api/cases").content == index.raw
        declarations = []
        for pointer in pointers:
            manifest = store.manifest(pointer.case_id)
            assert client.get(f"/api/cases/{pointer.case_id}/manifest").content == manifest.raw
            for declaration in adapter.artifacts(manifest.value):
                document = store.artifact(declaration.path)
                response = client.get("/api/artifacts/" + declaration.path)
                assert response.status_code == 200 and response.content == document.raw == (root / declaration.path).read_bytes()
                declarations.append(declaration.path)
        assert len(declarations) == (2 if provider == "plural" else len(pointers))
        assert client.get("/api/readiness").content == store.readiness().raw
        selected_pointer = pointers[0]
        manifest_path = root / selected_pointer.manifest_path
        manifest_raw = manifest_path.read_bytes()
        manifest = read_json(manifest_path)
        identity_field = "id" if provider == "plural" else "case_id"
        manifest[identity_field] = "OTHER_ID"
        store.registry.validate("manifest", manifest)
        write_json(manifest_path, manifest)
        assert_unavailable(client.get(f"/api/cases/{selected_pointer.case_id}/manifest"))
        manifest_path.write_bytes(manifest_raw)
        assert client.get(f"/api/cases/{selected_pointer.case_id}/manifest").status_code == 200
        declaration = adapter.artifacts(read_json(manifest_path))[0]
        artifact_path = root / declaration.path
        artifact = read_json(artifact_path)
        artifact[identity_field] = "OTHER_ID"
        store.registry.validate("artifact", artifact)
        write_json(artifact_path, artifact)
        replacement = artifact_path.read_bytes()
        manifest = read_json(manifest_path)
        slot = manifest["artifacts"][0] if provider == "plural" else manifest["artifact"]
        slot["bytes"] = len(replacement)
        if provider == "plural":
            slot["sha256"] = hashlib.sha256(replacement).hexdigest()
        write_json(manifest_path, manifest)
        assert_unavailable(client.get("/api/artifacts/" + declaration.path))
        readiness_path = root / "readiness.json"
        readiness_raw = readiness_path.read_bytes()
        readiness = read_json(readiness_path)
        readiness["unregistered"] = True
        write_json(readiness_path, readiness)
        assert_unavailable(client.get("/api/readiness"))
        readiness_path.write_bytes(readiness_raw)
        assert client.get("/api/readiness").status_code == 200


HISTORICAL_READER_LOCK = {
    "params-record": {
        "version": "1.0.0",
        "schema": "docs/contracts/schemas/params-record.schema.json",
        "sha256": "9bb67b0438a99919879390e60ed4c4fa5622d954b671b4fe65d0c84fa58c08d7"
    },
    "case-index": {
        "version": "2.0.0",
        "schema": "docs/contracts/schemas/case-index.schema.json",
        "sha256": "251a03c8b3443fbca43d836f6c3a317612bc0024cae17bd2eb0115ad8474e1b4"
    },
    "case-manifest": {
        "version": "4.0.0",
        "schema": "docs/contracts/schemas/case-manifest.schema.json",
        "sha256": "ee989d8e0168baadeea2ee8b4636217456cd295a8c9934319cccc7de6698d257"
    },
    "trace": {
        "version": "1.0.0",
        "schema": "docs/contracts/schemas/trace.schema.json",
        "sha256": "289a6a33872155448b1c8b41d39d26606e828f90f7d7b8447d8614d49b26202d"
    },
    "surrogate-model": {
        "version": "1.0.0",
        "schema": "docs/contracts/schemas/surrogate-model.schema.json",
        "sha256": "8c4389be72823246f840283ceb2a2d1ee0527d30b089559a11dc052ed75eb814"
    },
    "readiness": {
        "version": "1.0.0",
        "schema": "docs/contracts/schemas/readiness.schema.json",
        "sha256": "de86ae161c0f333c11b95884ef07fd3e7f59b54f74d513cb823a093889f76d5a"
    }
}



def _migration_module(name):
    """Load the actual ordinary metadata helper; callers never select a path."""
    import importlib.util
    path = ROOT / "scripts" / (name + ".py")
    assert name in {"check_contract_versions", "stamp_provider_readiness"}
    spec = importlib.util.spec_from_file_location("coverage_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _require_historical_readers(root, candidate_lock, versions):
    """An independent frozen-history oracle, separate from the offline lock's trust."""
    for name, expected in HISTORICAL_READER_LOCK.items():
        assert candidate_lock[name] == expected
        assert versions.digest(root / expected["schema"]) == expected["sha256"]


@pytest.mark.parametrize("fault", ("missing-major", "deleted-api", "stale-lock", "source-and-lock",
                                  "provider-digest", "provider-self-row", "provider-promotion"))
def test_adversarial_transport_history_and_readiness_migration(tmp_path, capsys, fault):
    from copy import deepcopy
    import hashlib

    versions = _migration_module("check_contract_versions")
    root = tmp_path / "history-root"
    contracts = root / "docs/contracts"
    contracts.mkdir(parents=True)
    catalog = contracts / "catalog.md"
    catalog.write_bytes((ROOT / "docs/contracts/catalog.md").read_bytes())
    rows, text = versions.catalog_rows(root)
    assert len(rows) == 7
    source_lock = read_json(ROOT / "docs/contracts/versions.lock.json")
    for row in rows:
        relative = row["schema file"]
        assert relative.startswith("docs/contracts/") and ".." not in Path(relative).parts
        target = root / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((ROOT / relative).read_bytes())
    assert versions.findings_for(root, rows, text, source_lock) == []
    _require_historical_readers(root, source_lock, versions)
    assert next(row for row in rows if row["id"] == "api")["version"] == "2.0.0"
    major = [line for line in text.splitlines() if line.startswith("| api | 2.0.0 |") and line.rstrip().endswith("| major |")]
    assert len(major) == 1
    if fault == "missing-major":
        changed_text = text.replace(major[0], "", 1)
        findings = versions.findings_for(root, rows, changed_text, source_lock)
        assert any(item.startswith("api: no History entry for its current version") for item in findings)
    elif fault == "deleted-api":
        block = text.split("## Contracts", 1)[1].split("## ", 1)[0]
        api_line = [line for line in block.splitlines() if line.startswith("|") and line.split("|")[1].strip() == "api"]
        assert len(api_line) == 1
        catalog.write_text(text.replace(api_line[0], "", 1), encoding="utf-8")
        changed_rows, changed_text = versions.catalog_rows(root)
        assert len(changed_rows) == 6 and all(row["id"] != "api" for row in changed_rows)
        findings = versions.findings_for(root, changed_rows, changed_text, source_lock)
        assert any(item.startswith("api: in the lock but not a catalog row") for item in findings)
    elif fault == "stale-lock":
        candidate = deepcopy(source_lock)
        candidate["api"]["version"] = "1.0.0"
        findings = versions.findings_for(root, rows, text, candidate)
        assert any(item.startswith("api: the catalog says 2.0.0, the lock 1.0.0") for item in findings)
    elif fault == "source-and-lock":
        candidate = deepcopy(source_lock)
        path = root / candidate["case-index"]["schema"]
        old = read_json(path)
        changed = deepcopy(old)
        changed["required"].append("unregistered_history_plant")
        write_json(path, changed)
        candidate["case-index"]["sha256"] = versions.digest(path)
        # Offline lock equality alone explicitly trusts a hand-edited lock. The
        # independent history pin and actual mechanical diff must still refute it.
        assert versions.findings_for(root, rows, text, candidate) == []
        with pytest.raises(AssertionError):
            _require_historical_readers(root, candidate, versions)
        assert any("newly required" in item for item in versions.breaking(old, changed))
    else:
        stamp = _migration_module("stamp_provider_readiness")
        source = read_json(ROOT / "docs/contracts/fixtures/data/derived/readiness.json")
        original = deepcopy(source)
        stamped = stamp.stamp_document(catalog, source)
        assert source == original and len(stamped["contracts"]) == 6
        assert stamped["catalog_sha256"] == hashlib.sha256(catalog.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        if fault == "provider-self-row":
            source["contracts"].append({**source["contracts"][0], "id": "readiness"})
            with pytest.raises(ValueError, match="self-row"):
                stamp.stamp_document(catalog, source)
        elif fault == "provider-promotion":
            next(row for row in source["contracts"] if row["id"] == "api").update(state="available", provenance="real", reason=None)
            with pytest.raises(ValueError, match="availability"):
                stamp.stamp_document(catalog, source)
        else:
            source_path, output = tmp_path / "provider-source.json", tmp_path / "provider-output.json"
            write_json(source_path, source)
            command = ["--source", str(source_path), "--catalog", str(catalog), "--output", str(output)]
            assert stamp.main(command) == 0 and stamp.main([*command, "--check"]) == 0
            corrupt = read_json(output)
            corrupt["catalog_sha256"] = "0" * 64
            write_json(output, corrupt)
            corrupted_raw = output.read_bytes()
            assert stamp.main([*command, "--check"]) == 1
            assert "provider-readiness: not current" in capsys.readouterr().out
            assert output.read_bytes() == corrupted_raw and read_json(source_path) == original



@pytest.mark.parametrize("role", ("index", "manifest", "artifact", "readiness"))
@pytest.mark.parametrize("extra", (0, 1), ids=("exact-bound", "bound-plus-one"))
def test_adversarial_all_document_read_boundaries(tmp_path, monkeypatch, role, extra):
    """Whitespace is only a byte-boundary control, never representative resource evidence."""
    import hashlib
    from app.services import content
    from app.services.contracts import Unavailable

    root, contract = authored_tree(tmp_path)
    path, url, method, arguments = _coverage_role(root, role)
    expected_bounds = {"index": 1024**2, "manifest": 64 * 1024, "artifact": 20 * 1024**2, "readiness": 1024**2}
    limit = getattr(contract.limits, role + "_bytes")
    assert limit == expected_bounds[role]
    with explicit_client(root, contract) as client:
        store = client.app.state.content_store
        assert client.get(url).status_code == 200
        expected_value, original = read_json(path), path.read_bytes()
        digest = hashlib.sha256()
        remaining = limit - len(original)
        assert remaining > 0
        with path.open("wb") as output:
            output.write(original)
            digest.update(original)
            while remaining:
                chunk = b" " * min(65536, remaining)
                output.write(chunk)
                digest.update(chunk)
                remaining -= len(chunk)
        assert path.stat().st_size == limit
        if role == "artifact":
            manifest_path = root / "manifests/LOT_A.json"
            manifest = read_json(manifest_path)
            manifest["artifacts"][0].update(bytes=limit, sha256=digest.hexdigest())
            write_json(manifest_path, manifest)
        if extra:
            with path.open("ab") as output:
                output.write(b" ")
        original_open, original_fdopen = content.os.open, content.os.fdopen
        descriptors, reads, streams = set(), [], []

        def observe_open(target, *args, **kwargs):
            descriptor = original_open(target, *args, **kwargs)
            if Path(target) == path:
                descriptors.add(descriptor)
            return descriptor

        class ObservedStream:
            def __init__(self, wrapped):
                self.wrapped, self.descriptor, self.closes = wrapped, wrapped.fileno(), 0
                streams.append(self)

            def fileno(self):
                return self.descriptor

            def read(self, bound):
                reads.append(bound)
                return self.wrapped.read(bound)

            def close(self):
                self.closes += 1
                try:
                    self.wrapped.close()
                finally:
                    descriptors.discard(self.descriptor)

        def observe_fdopen(descriptor, *args, **kwargs):
            wrapped = original_fdopen(descriptor, *args, **kwargs)
            return ObservedStream(wrapped) if descriptor in descriptors else wrapped

        with monkeypatch.context() as ports:
            ports.setattr(content.os, "open", observe_open)
            ports.setattr(content.os, "fdopen", observe_fdopen)
            if extra:
                with pytest.raises(Unavailable) as failure:
                    getattr(store, method)(*arguments)
                assert failure.value.code == "bounds"
                assert reads == [], "oversized selected file must refuse before payload read"
            else:
                document = getattr(store, method)(*arguments)
                assert len(document.raw) == limit and document.value == expected_value
                assert reads == [limit + 1]
        assert len(streams) == 1 and streams[0].closes == 1 and streams[0].wrapped.closed
        assert descriptors == set()
