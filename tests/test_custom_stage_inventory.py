"""Real external stage admission; no installs, science or payload fabrication."""
from __future__ import annotations

import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")


@pytest.fixture
def workflow():
    spec = importlib.util.spec_from_file_location("custom_inventory_workflow", ROOT / "scripts/local/workflow.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def stage_fixture(tmp_path, workflow):
    root, stage = tmp_path / "source with spaces", tmp_path / "external stage"
    config = {
        "required": ["data/derived/current.json", "data/derived/readiness.json"],
        "promote": ["data/derived", "models"],
        "readiness_provider": "scripts/local/provider.py",
        "readiness_check": "scripts/check_custom.py",
        "validators": [{"script": "scripts/validate_custom.py", "args": ["{stage}"]}],
        "generation": [],
    }
    write(root / "VERSION", "0.01.000\n")
    write(root / "product.json", '{}\n')
    write(root / "app/openapi.json", '{}\n')
    write(root / "scripts/local/workflow.json", json.dumps(config))
    write(root / "scripts/local/provider.py", '# Fixture provider; actual checker owns availability semantics.\n')
    write(root / "docs/contracts/catalog.md", '''| id | documents |
|---|---|
| old | data/derived/legacy/*.json |
| optional | models/optional.json |
| absent | models/untrained.json |
''')
    write(root / "data/derived/legacy/old.json", '{"legacy":true}')
    write(root / "models/optional.json", '{"legacy":true}')
    write(root / "scripts/check_custom.py", '''import json,sys
from pathlib import Path
stage=Path(sys.argv[1])
current=json.loads((stage/'data/derived/current.json').read_text())
if current.get('reject_checker'): raise SystemExit(23)
ready=json.loads((stage/'data/derived/readiness.json').read_text())
assert ready['boundaries']==[{'id':'optional','state':'missing','reason':'Not trained in this native-capability fixture'}], 'Dishonest availability refused by actual readiness checker'
assert not (stage/'models/optional.json').exists()
print('actual-custom-readiness-checker-ran')
''')
    write(root / "scripts/validate_custom.py", '''import json,sys
from pathlib import Path
stage=Path(sys.argv[1])
current=json.loads((stage/'data/derived/current.json').read_text())
if current.get('reject_validator'): raise SystemExit(29)
expected={'current.json','readiness.json'}
assert {p.name for p in (stage/'data/derived').rglob('*') if p.is_file()}==expected, 'Unknown payload refused by actual product validator'
assert not any((stage/'models').iterdir())
print('actual-custom-payload-validator-ran')
''')
    for name in ("VERSION", "product.json", "app/openapi.json", "docs/contracts/catalog.md"):
        target = stage / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / name, target)
    (stage / "models").mkdir()
    write(stage / "data/derived/current.json", '{"engine_version":"0.01.000","kind":"native-capability fixture"}')
    write(stage / "data/derived/readiness.json", json.dumps({"product_version":"0.01.000","boundaries":[{"id":"optional","state":"missing","reason":"Not trained in this native-capability fixture"}]}))
    env = {key:os.environ[key] for key in ("SystemRoot", "PATH", "TEMP", "TMP") if key in os.environ}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return root, config, stage, env


def seal(workflow, root, config, stage):
    write(stage / "local-generation.json", json.dumps({"source":workflow.source_identity(root,config),"files":workflow.payload_hashes(stage,config)}))


def admit(workflow, fixture):
    root, config, stage, env = fixture
    return workflow.validate_stage(root, config, stage, Path(sys.executable), env, receipt=True)


def test_adversarial_custom_stage_executes_real_guards_without_old_glob_payload(workflow, stage_fixture, capfd):
    root, config, stage, _ = stage_fixture
    seal(workflow, root, config, stage)
    admitted = admit(workflow, stage_fixture)
    output = capfd.readouterr().out
    assert 'actual-custom-readiness-checker-ran' in output
    assert 'actual-custom-payload-validator-ran' in output
    assert set(admitted['files']) == set(config['required'])
    assert workflow.required_paths(root, config) == sorted(config['required'])
    assert not (stage / 'data/derived/legacy').exists()
    assert not (stage / 'models/untrained.json').exists()


@pytest.mark.parametrize('field,value', [('readiness_check',None),('readiness_check',''),('readiness_check','  '),('validators',None),('validators',[]),('validators',{})])
def test_adversarial_custom_inventory_requires_checker_and_validators(workflow, stage_fixture, field, value):
    root, config, _, _ = stage_fixture
    config[field] = value
    with pytest.raises(workflow.Failure, match='readiness_check|validators'):
        workflow.required_paths(root, config)


@pytest.mark.parametrize('failure', ['missing-required','absent-checker','absent-validator','broken-checker','broken-validator','dishonest-readiness','unknown-payload'])
def test_adversarial_actual_guard_failures_and_missing_required_are_refused(workflow, stage_fixture, failure, capfd):
    root, config, stage, _ = stage_fixture
    expected = None
    if failure == 'missing-required':
        (stage / 'data/derived/current.json').unlink()
        expected = 'Partial stage'
    elif failure in {'absent-checker','absent-validator'}:
        (root / ('scripts/check_custom.py' if failure == 'absent-checker' else 'scripts/validate_custom.py')).unlink()
    elif failure == 'unknown-payload':
        write(stage / 'data/derived/unknown.json', '{}')
    elif failure == 'dishonest-readiness':
        path = stage / 'data/derived/readiness.json'
        ready = json.loads(path.read_text())
        ready['boundaries'][0]['state'] = 'available'
        write(path, json.dumps(ready))
        config['readiness_exceptions'] = {'optional':'available'}  # Cannot waive the actual custom guard.
        write(root / 'scripts/local/workflow.json', json.dumps(config))
    else:
        path = stage / 'data/derived/current.json'
        current = json.loads(path.read_text())
        current['reject_checker' if failure == 'broken-checker' else 'reject_validator'] = True
        write(path, json.dumps(current))
    seal(workflow, root, config, stage)
    with pytest.raises(workflow.Failure, match=expected) as error:
        admit(workflow, stage_fixture)
    if failure == 'broken-checker': assert error.value.code == 23
    if failure == 'broken-validator': assert error.value.code == 29
    if failure in {'absent-checker','absent-validator'}: assert error.value.code == 2
    if failure == 'unknown-payload': assert 'Unknown payload refused by actual product validator' in capfd.readouterr().err
    if failure == 'dishonest-readiness': assert 'Dishonest availability refused by actual readiness checker' in capfd.readouterr().err


def test_adversarial_default_inventory_retains_catalog_expansion_and_exceptions(workflow, stage_fixture):
    root, config, _, _ = stage_fixture
    config.pop('readiness_provider')
    expanded = set(config['required']) | {'data/derived/legacy/old.json','models/optional.json','models/untrained.json'}
    assert workflow.required_paths(root, config) == sorted(expanded)
    config['readiness_exceptions'] = {'optional':'missing','absent':'training'}
    assert workflow.required_paths(root, config) == sorted(set(config['required']) | {'data/derived/legacy/old.json'})
    config['readiness_exceptions']['optional'] = 'partial'
    assert 'models/optional.json' in workflow.required_paths(root, config)
    config['required'].append('models/untrained.json')
    assert 'models/untrained.json' in workflow.required_paths(root, config)  # Explicit required inventory always wins.


@pytest.mark.parametrize('tamper', ['source','catalog','payload','version'])
def test_adversarial_custom_stage_identity_and_versions_remain_checked(workflow, stage_fixture, tamper):
    root, config, stage, _ = stage_fixture
    seal(workflow, root, config, stage)
    if tamper == 'source':
        with (root / 'scripts/check_custom.py').open('a') as stream: stream.write('\n# Changed after receipt\n')
    elif tamper == 'catalog':
        with (stage / 'docs/contracts/catalog.md').open('a') as stream: stream.write('\nChanged stage metadata\n')
    elif tamper == 'payload':
        write(stage / 'data/derived/current.json', '{}')
    else:
        write(stage / 'data/derived/current.json', '{"engine_version":"stale"}')
        seal(workflow, root, config, stage)
    with pytest.raises(workflow.Failure, match='fingerprint|metadata|Mixed/stale'):
        admit(workflow, stage_fixture)
