"""HTTP2 migration controls on actual app/metadata/tools, no live service.

The bake is synthetic and the provider is a structural fixture. Neither proves
domain accuracy or production availability. All authored corruptions and tool
outputs live in pytest's external temporary tree.
"""
from __future__ import annotations

from copy import deepcopy
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402

CONTRACTS = ROOT / "docs/contracts"
TREES = (ROOT / "data/derived", CONTRACTS / "fixtures/data/derived")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def catalog_rows():
    section = (CONTRACTS / "catalog.md").read_text(encoding="utf-8").split("## Contracts", 1)[1].split("## ", 1)[0]
    cells = [[cell.strip() for cell in line.strip().strip("|").split("|")]
             for line in section.splitlines() if line.startswith("|")]
    return [dict(zip(cells[0], row, strict=True)) for row in cells[2:]]


def test_transport_version_joins_runtime_committed_catalog_and_lock():
    app = create_app()
    assert app.version == "2.0.0", "HTTP contract version must be separate from product VERSION"
    assert app.openapi()["info"]["version"] == read(CONTRACTS / "api.openapi.json")["info"]["version"] == app.version
    assert next(row for row in catalog_rows() if row["id"] == "api")["version"] == app.version
    assert read(CONTRACTS / "versions.lock.json")["api"]["version"] == app.version


@pytest.mark.parametrize("tree", TREES, ids=["synthetic-bake", "structural-provider"])
def test_transport_major_history_and_six_entry_readiness(tree):
    rows = catalog_rows()
    assert len(rows) == 7
    document = read(tree / "readiness.json")
    assert [row["id"] for row in document["contracts"]] == [row["id"] for row in rows if row["id"] != "readiness"]
    assert len(document["contracts"]) == 6
    api = next(row for row in document["contracts"] if row["id"] == "api")
    assert api["version"] == "2.0.0"
    assert (api["state"], api["provenance"]) == ("missing", None)
    catalog = (CONTRACTS / "catalog.md").read_bytes().replace(b"\r\n", b"\n")
    assert document["catalog_sha256"] == hashlib.sha256(catalog).hexdigest()
    history = catalog.decode().split("## History", 1)[1]
    assert any(line.startswith("| api | 2.0.0 |") and line.rstrip().endswith("| major |") for line in history.splitlines())


def test_actual_mounted_metadata_matches_committed_http_contract():
    from fastapi.routing import iter_route_contexts
    app = create_app()
    actual = app.openapi()
    committed = read(CONTRACTS / "api.openapi.json")
    mounted = {(row.path_format, method) for row in iter_route_contexts(app.routes) for method in row.methods or ()}
    assert mounted == {(path, method.upper()) for path, operations in actual["paths"].items() for method in operations}
    assert actual["paths"] == committed["paths"]
    assert actual["components"] == committed["components"]


@pytest.mark.parametrize("tree", TREES, ids=["synthetic-bake", "structural-provider"])
def test_immutable_http2_contrasts_with_explicit_historical_v1_overlay(tree):
    raw = (tree / "readiness.json").read_bytes()
    original = json.loads(raw)
    historical = deepcopy(original)
    next(row for row in historical["contracts"] if row["id"] == "api").update(
        status="real", state="available", provenance="real", reason=None, missing=[])
    # This is the documented old expected contract, not execution of an old app.
    assert historical != original
    with TestClient(create_app(settings=Settings(data_dir=str(tree)))) as client:
        assert client.get("/health").json() == {"status": "ok"}
        response = client.get("/api/readiness", headers={"Accept-Encoding": "identity"})
        assert response.status_code == 200 and response.content == raw
        assert response.json() != historical and (tree / "readiness.json").read_bytes() == raw


@contextmanager
def use_actual_metadata_in_shared_validator(monkeypatch, tmp_path, app):
    import contract_schemas as schemas
    target = tmp_path / "actual.openapi.json"
    target.write_text(json.dumps(app.openapi()), encoding="utf-8")
    monkeypatch.setattr(schemas, "OPENAPI", target)
    for cached in (schemas.registry, schemas.validator, schemas.response_validator):
        cached.cache_clear()
    try:
        yield schemas
    finally:
        for cached in (schemas.registry, schemas.validator, schemas.response_validator):
            cached.cache_clear()


def test_shared_response_validator_accepts_actual_embedded_resource_body(monkeypatch, tmp_path):
    app = create_app()
    with TestClient(app) as client:
        response = client.get("/api/cases")
        assert response.status_code == 200
        with use_actual_metadata_in_shared_validator(monkeypatch, tmp_path, app) as schemas:
            assert schemas.response_errors("/api/cases", "get", 200, response.json()) == []


def test_shared_response_validator_resolves_actual_default500(monkeypatch, tmp_path):
    from app.routers.content import get_store
    app = create_app()

    def failed_dependency():
        raise RuntimeError("authored programmer failure")

    app.dependency_overrides[get_store] = failed_dependency
    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/api/cases")
        assert response.status_code == 500 and response.json() == {"detail": "internal server error"}
        with use_actual_metadata_in_shared_validator(monkeypatch, tmp_path, app) as schemas:
            assert schemas.response_errors("/api/cases", "get", 500, response.json()) == []


def test_actual_codegen_accepts_current_source_verified_embedded_metadata(tmp_path):
    node = shutil.which("node")
    assert node and (ROOT / "frontend/node_modules/openapi-typescript").is_dir(), "existing Node dependencies are required"
    assert shutil.disk_usage(tmp_path).free > 20 * 1024 ** 3
    stage = tmp_path / "stage"
    for relative in ("frontend/package.json", "frontend/scripts/gen-contract-types.mjs",
                     "frontend/scripts/normalize-contract-document.mjs",
                     "frontend/scripts/codegen-compatibility.mjs", "docs/contracts/api.openapi.json"):
        target = stage / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / relative, target)
    shutil.copytree(CONTRACTS / "schemas", stage / "docs/contracts/schemas")
    source_modules, copied_modules = ROOT / "frontend/node_modules", stage / "frontend/node_modules"
    if os.name == "nt":
        # Deep installed vendor fixtures can exceed the Win32 copy path limit.
        # This changes only copy addressing, not the copied dependency contents.
        source_modules = Path("\\\\?\\" + str(source_modules.resolve()))
        copied_modules = Path("\\\\?\\" + str(copied_modules.resolve()))
    shutil.copytree(source_modules, copied_modules)
    output = stage / "frontend/src/lib/contract.gen.ts"
    output.parent.mkdir(parents=True)
    preload = tmp_path / "deny-network.mjs"
    preload.write_text("""import fs from 'node:fs';import http from 'node:http';import https from 'node:https';
import net from 'node:net';import tls from 'node:tls';import {syncBuiltinESMExports} from 'node:module';
const attempts=[];const deny=(kind)=>(...args)=>{attempts.push({kind,target:String(args[0])});throw new Error('NETWORK_DENIED:'+kind);};
globalThis.fetch=deny('fetch');for(const [label,mod,keys] of [['http',http,['get','request']],['https',https,['get','request']],['net',net,['connect','createConnection']],['tls',tls,['connect']]])for(const key of keys)mod[key]=deny(label+'.'+key);
syncBuiltinESMExports();process.on('exit',()=>fs.writeFileSync(process.env.NETWORK_RECEIPT,JSON.stringify({attempts})));
""", encoding="utf-8")
    env = {**os.environ, "NETWORK_RECEIPT": str(tmp_path / "network.json"), "CAOS_TEMP_ROOT": str(tmp_path)}
    command = [node, "--import", preload.as_uri(), str(stage / "frontend/scripts/gen-contract-types.mjs")]
    # The unmodified legacy CLI ignores new flags: execute only this exact D copy.
    baseline = subprocess.run(command, cwd=stage / "frontend", env=env, capture_output=True, timeout=60)
    assert baseline.returncode == 0, baseline.stderr.decode(errors="replace")
    assert output.read_bytes() == (ROOT / "frontend/src/lib/contract.gen.ts").read_bytes()
    assert read(tmp_path / "network.json")["attempts"] == []
    app = create_app()
    document = app.openapi()
    document["x-caos-source-schemas"] = [{
        "role": role, "component": binding.component, "path": binding.path.relative_to(CONTRACTS).as_posix(),
        "sha256": hashlib.sha256(binding.path.read_bytes().replace(b"\r\n", b"\n")).hexdigest(),
    } for role, binding in sorted(app.state.content_store.registry.bindings.items())]
    (stage / "docs/contracts/api.openapi.json").write_text(json.dumps(document), encoding="utf-8")
    candidate = subprocess.run(command, cwd=stage / "frontend", env=env, capture_output=True, timeout=60)
    (tmp_path / "candidate.stderr").write_bytes(candidate.stderr)
    assert candidate.returncode == 0, candidate.stderr.decode(errors="replace")
    assert read(tmp_path / "network.json")["attempts"] == []


def actual_exporter():
    import importlib.util
    path = ROOT / "scripts/export_dormant_openapi.py"
    assert path.is_file(), "the reviewed actual-app exporter API is absent"
    spec = importlib.util.spec_from_file_location("dormant_openapi_exporter", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_exporter_is_the_actual_app_plus_exact_source_bindings(tmp_path):
    exporter = actual_exporter()
    target = tmp_path / "actual.openapi.json"
    assert exporter.main(["--output", str(target)]) == 0
    document = read(target)
    manifest = document.pop("x-caos-source-schemas")
    app = create_app()
    assert document == app.openapi()
    expected = [{"role": role, "component": binding.component,
                 "path": binding.path.relative_to(CONTRACTS).as_posix(),
                 "sha256": hashlib.sha256(binding.path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()}
                for role, binding in sorted(app.state.content_store.registry.bindings.items())]
    assert manifest == expected and len(manifest) == 4
    assert exporter.main(["--check", "--output", str(target)]) == 0


def test_exporter_check_refuses_hand_edited_metadata_with_matching_source_hashes(tmp_path, capsys):
    exporter = actual_exporter()
    target = tmp_path / "forged.openapi.json"
    assert exporter.main(["--output", str(target)]) == 0
    document = read(target)
    original_manifest = deepcopy(document["x-caos-source-schemas"])
    document["components"]["schemas"]["CaseIndex"]["properties"]["n_cases"]["type"] = "string"
    target.write_text(json.dumps(document), encoding="utf-8")
    assert read(target)["x-caos-source-schemas"] == original_manifest
    assert exporter.main(["--check", "--output", str(target)]) == 1
    assert "openapi: not current" in capsys.readouterr().out


def test_exporter_source_manifest_refuses_aliases_and_changed_source_views(tmp_path):
    from app.services.contracts import SchemaBinding, SchemaRegistry
    exporter = actual_exporter()
    original = create_app().state.content_store.registry
    sources = tmp_path / "contracts"
    sources.mkdir()
    bindings = {}
    for role, binding in original.bindings.items():
        target = sources / binding.path.name
        shutil.copy2(binding.path, target)
        bindings[role] = SchemaBinding(target, binding.component)
    registry = SchemaRegistry(bindings)
    manifest = exporter.source_manifest(registry, sources)
    assert len(manifest) == 4
    path = bindings["index"].path
    schema = read(path)
    schema["properties"]["n_cases"]["type"] = "string"
    path.write_text(json.dumps(schema), encoding="utf-8")
    with pytest.raises(ValueError, match="changed"):
        exporter.source_manifest(registry, sources)
    shutil.copy2(original.bindings["index"].path, path)
    bindings["artifact"] = SchemaBinding(path, "AliasedArtifact")
    with pytest.raises(ValueError, match="Aliased"):
        exporter.source_manifest(SchemaRegistry(bindings), sources)


def test_shared_dynamic_resource_scope_matches_actual_runtime_refusal(monkeypatch, tmp_path):
    from app.content_contract import ExampleContentContract
    from app.services.contracts import SchemaBinding, Unavailable
    tree, strict = tmp_path / "tree.json", tmp_path / "strict.json"
    tree.write_text(json.dumps({"$id": "https://authored.invalid/tree", "$dynamicAnchor": "node", "type": "object",
        "required": ["id"], "properties": {"id": {"type": "string"},
        "children": {"type": "array", "items": {"$dynamicRef": "#node"}}}}), encoding="utf-8")
    strict.write_text(json.dumps({"$id": "https://authored.invalid/strict", "$dynamicAnchor": "node",
        "$ref": "https://authored.invalid/tree", "unevaluatedProperties": False}), encoding="utf-8")
    bindings = dict.fromkeys(("index", "manifest", "artifact", "readiness"), SchemaBinding(strict, "StrictTree"))
    bindings["tree"] = SchemaBinding(tree, "BaseTree")
    app = create_app(contract=ExampleContentContract(schemas=bindings))
    good = {"id": "authored"}
    bad = {"id": "authored", "children": [{"id": "child", "extra": True}]}
    runtime = app.state.content_store.registry
    runtime.validate("index", good)
    with pytest.raises(Unavailable):
        runtime.validate("index", bad)
    with use_actual_metadata_in_shared_validator(monkeypatch, tmp_path, app) as schemas:
        assert schemas.response_errors("/api/cases", "get", 200, good) == []
        assert schemas.response_errors("/api/cases", "get", 200, bad)
        assert schemas.component_errors("StrictTree", good) == []
        assert schemas.component_errors("StrictTree", bad)


def test_shared_registry_refuses_unregistered_retrieval(monkeypatch, tmp_path):
    from referencing.exceptions import Unresolvable
    with use_actual_metadata_in_shared_validator(monkeypatch, tmp_path, create_app()) as schemas:
        with pytest.raises(Unresolvable):
            schemas.registry().resolver().lookup("https://unregistered.invalid/forbidden")


def test_exporter_check_reads_a_valid_regular_output_with_a_bound(tmp_path, monkeypatch):
    from app.services.contracts import MAX_DOCUMENT_BYTES
    exporter = actual_exporter()
    target = tmp_path / "bounded.openapi.json"
    assert exporter.main(["--output", str(target)]) == 0
    original, reads = Path.open, []

    class ObservedInput:
        def __init__(self, wrapped):
            self.wrapped = wrapped

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.wrapped.close()

        def read(self, size=-1):
            reads.append(size)
            assert 0 <= size <= MAX_DOCUMENT_BYTES + 1, "unbounded exporter check read"
            return self.wrapped.read(size)

    def observe(path, *args, **kwargs):
        stream = original(path, *args, **kwargs)
        mode = args[0] if args else kwargs.get("mode", "r")
        return ObservedInput(stream) if path == target and mode == "rb" else stream

    monkeypatch.setattr(Path, "open", observe)
    assert exporter.main(["--check", "--output", str(target)]) == 0
    assert reads == [MAX_DOCUMENT_BYTES + 1]


def test_exporter_check_refuses_sparse_oversized_output_before_reading(tmp_path, monkeypatch):
    from app.services.contracts import MAX_DOCUMENT_BYTES
    exporter = actual_exporter()
    target = tmp_path / "oversized.openapi.json"
    with target.open("wb") as output:
        output.truncate(MAX_DOCUMENT_BYTES + 1)  # no giant authored in-memory fixture
    original, reads = Path.open, []

    def refuse_read(path, *args, **kwargs):
        mode = args[0] if args else kwargs.get("mode", "r")
        if path == target and mode == "rb":
            reads.append(True)
            raise AssertionError("oversized output must be refused before opening")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", refuse_read)
    assert exporter.main(["--check", "--output", str(target)]) == 1
    assert reads == []


def actual_provider_stamp():
    import importlib.util
    path = ROOT / "scripts/stamp_provider_readiness.py"
    assert path.is_file(), "the reviewed structural metadata stamp API is absent"
    spec = importlib.util.spec_from_file_location("structural_provider_stamp", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_provider_stamp_preserves_all_authored_state_and_product_fields():
    stamp = actual_provider_stamp()
    source = read(TREES[1] / "readiness.json")
    original = deepcopy(source)
    stamped = stamp.stamp_document(CONTRACTS / "catalog.md", source)
    assert source == original and len(stamped["contracts"]) == 6
    # The authored provider fixture has version zero, independently of VERSION.
    fixture_version = f"{0}.{0:02d}.{0:03d}"
    assert stamped["product_version"] == source["product_version"] == fixture_version
    assert stamped["catalog_sha256"] == hashlib.sha256((CONTRACTS / "catalog.md").read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    normalized = deepcopy(stamped)
    normalized["catalog_sha256"] = source["catalog_sha256"]
    for row, old in zip(normalized["contracts"], source["contracts"], strict=True):
        row["version"] = old["version"]
    assert normalized == source


def test_provider_stamp_cli_checks_currency_without_repairing_output(tmp_path):
    stamp = actual_provider_stamp()
    source = TREES[1] / "readiness.json"
    before = source.read_bytes()
    target = tmp_path / "provider.json"
    options = ["--source", str(source), "--catalog", str(CONTRACTS / "catalog.md"), "--output", str(target)]
    assert stamp.main(options) == 0 and stamp.main([*options, "--check"]) == 0
    changed = read(target)
    changed["catalog_sha256"] = "0" * 64
    target.write_text(json.dumps(changed), encoding="utf-8")
    corrupt_bytes = target.read_bytes()
    assert stamp.main([*options, "--check"]) == 1
    assert target.read_bytes() == corrupt_bytes and source.read_bytes() == before


def test_provider_stamp_refuses_availability_upgrade_and_a_forced_self_row():
    stamp = actual_provider_stamp()
    source = read(TREES[1] / "readiness.json")
    promoted = deepcopy(source)
    next(row for row in promoted["contracts"] if row["id"] == "api").update(
        state="available", provenance="real", reason=None)
    with pytest.raises(ValueError, match="availability"):
        stamp.stamp_document(CONTRACTS / "catalog.md", promoted)
    self_row = deepcopy(source)
    self_row["contracts"].append({**self_row["contracts"][0], "id": "readiness"})
    with pytest.raises(ValueError, match="self-row"):
        stamp.stamp_document(CONTRACTS / "catalog.md", self_row)


@pytest.mark.parametrize("mutation", (
    "parameter-schema", "parameter-required", "parameter-location",
    "response-schema", "response-status", "response-body",
))
def test_adversarial_actual_metadata_parameter_and_response_mutations(tmp_path, capsys, mutation):
    """Real exported metadata comparison must reject each independent contract drift."""
    exporter = actual_exporter()
    target = tmp_path / "metadata-parity.openapi.json"
    assert exporter.main(["--output", str(target)]) == 0
    baseline_raw = target.read_bytes()
    baseline = read(target)
    actual = create_app().openapi()
    assert baseline["paths"] == actual["paths"]
    assert baseline["components"] == actual["components"]
    assert exporter.main(["--check", "--output", str(target)]) == 0
    assert "openapi: current" in capsys.readouterr().out

    document = deepcopy(baseline)
    manifest_operations = [operations["get"] for operations in document["paths"].values()
                           if operations.get("get", {}).get("operationId") == "getManifest"]
    assert len(manifest_operations) == 1
    operation = manifest_operations[0]
    parameters = [parameter for parameter in operation["parameters"] if parameter["in"] == "path"]
    assert len(parameters) == 1 and parameters[0]["required"] is True
    assert parameters[0]["schema"]["type"] == "string"
    assert "200" in operation["responses"] and "418" not in operation["responses"]

    if mutation == "parameter-schema":
        parameters[0]["schema"]["type"] = "integer"
    elif mutation == "parameter-required":
        parameters[0]["required"] = False
    elif mutation == "parameter-location":
        parameters[0]["in"] = "query"
    elif mutation == "response-schema":
        operation["responses"]["200"]["content"]["application/json"]["schema"] = {"type": "string"}
    elif mutation == "response-status":
        operation["responses"]["418"] = operation["responses"].pop("200")
    else:
        assert mutation == "response-body"
        component = document["components"]["schemas"]["CaseManifest"]
        assert component["properties"]["case_id"]["type"] == "string"
        component["properties"]["case_id"]["type"] = "integer"

    assert document != baseline
    assert document["x-caos-source-schemas"] == baseline["x-caos-source-schemas"]
    target.write_text(json.dumps(document, ensure_ascii=False), encoding="utf-8")
    mutated_raw = target.read_bytes()
    assert exporter.main(["--check", "--output", str(target)]) == 1
    message = capsys.readouterr().out
    assert "openapi: not current" in message and "openapi: refused" not in message
    assert target.read_bytes() == mutated_raw, "check must not repair the planted metadata"
    target.write_bytes(baseline_raw)
    assert exporter.main(["--check", "--output", str(target)]) == 0
    assert target.read_bytes() == baseline_raw
    assert "openapi: current" in capsys.readouterr().out
