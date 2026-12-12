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
