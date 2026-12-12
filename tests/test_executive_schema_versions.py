"""Actual installed2.1 schema and semantic guard, never a relabeled positive fixture."""
from __future__ import annotations
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
SCHEMA='frontend/node_modules/@fasl-work/caos-app-shell/src/content/executive.schema.json'
NOTE={'en':'No causal share has been measured for this source population.','es':'No se ha medido una proporción causal para esta población de origen.'}


@pytest.fixture
def executive(tmp_path,monkeypatch):
    tree=tmp_path/'actual current schema fixture';schema=ROOT/SCHEMA
    original_schema=json.loads(schema.read_text(encoding='utf-8'))
    assert original_schema['title']=='CAOS executive view data, version 2.1.0','Install the current pinned shell; this test does not relabel an old schema.'
    target=tree/SCHEMA;target.parent.mkdir(parents=True);shutil.copyfile(schema,target)
    data=json.loads((ROOT/'content/executive.json').read_text(encoding='utf-8'))
    for cause in data['pain']['causes']:
        cause['weight']=100//len(data['pain']['causes']);cause.pop('weight_note',None)
    for illustration in data['illustrations'].values():
        paths=[illustration['file']] if isinstance(illustration['file'],str) else list(illustration['file'].values())
        for name in paths:
            target=tree/'frontend/public'/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/'frontend/public'/name,target)
    path=tree/'content/executive.json';path.parent.mkdir(parents=True)
    monkeypatch.setattr(sys,'argv',['check_sdd.py'])
    spec=importlib.util.spec_from_file_location('tested_executive_schema',ROOT/'scripts/check_sdd.py')
    guard=importlib.util.module_from_spec(spec);spec.loader.exec_module(guard);monkeypatch.setattr(guard,'ROOT',tree)
    def validate():
        path.write_text(json.dumps(data,ensure_ascii=False),encoding='utf-8')
        before=hashlib.sha256(path.read_bytes()).hexdigest()
        findings=guard.executive_findings()
        assert hashlib.sha256(path.read_bytes()).hexdigest()==before
        return findings
    return tree,data,validate


def test_adversarial_current_integer_and_unknown_data_validate_read_only(executive):
    _,data,validate=executive
    assert validate()==[]
    for cause in data['pain']['causes']: cause.update(weight=None,weight_note=dict(NOTE))
    assert validate()==[]
    assert all(cause['weight'] is None for cause in data['pain']['causes'])


@pytest.mark.parametrize('plant',['missing','short-en','short-es','multi-en','multi-es','not-bilingual','not-object'])
def test_adversarial_unknown_weights_require_substantive_one_sentence_notes(executive,plant):
    _,data,validate=executive;cause=data['pain']['causes'][0];cause.update(weight=None,weight_note=dict(NOTE))
    if plant=='missing': del cause['weight_note']
    elif plant=='short-en': cause['weight_note']['en']='Unknown.'
    elif plant=='short-es': cause['weight_note']['es']='Sin medir.'
    elif plant=='multi-en': cause['weight_note']['en']+=' Further observations are required before any causal estimate can be supported.'
    elif plant=='multi-es': cause['weight_note']['es']+=' Se requieren observaciones adicionales antes de fundamentar una estimación causal.'
    elif plant=='not-bilingual': del cause['weight_note']['es']
    else: cause['weight_note']='Missing quantification'
    findings=validate();assert any('weight_note' in line for line in findings),findings


@pytest.mark.parametrize('version',['1.0.0','2.0.0','9.9.9','2.1.0-unsupported','2.1.0.1'])
def test_adversarial_noncurrent_schema_markers_are_refused(executive,version):
    tree,_,validate=executive;path=tree/SCHEMA;schema=json.loads(path.read_text());schema['title']='CAOS executive view data, version '+version;path.write_text(json.dumps(schema))
    findings=validate();assert any('not version 2.1.0' in line for line in findings),findings


@pytest.mark.parametrize('plant',['boolean','zero','out-of-range','known-sum','extra-field','four-cs','owner','source','depth','word-limit'])
def test_adversarial_weights_and_existing_semantics_remain_strict(executive,plant):
    _,data,validate=executive;cause=data['pain']['causes'][0]
    expected='pain.causes'
    if plant in {'boolean','zero','out-of-range'}: cause['weight']={'boolean':True,'zero':0,'out-of-range':101}[plant]
    elif plant=='known-sum':
        for item in data['pain']['causes']: item.update(weight=None,weight_note=dict(NOTE))
        data['pain']['causes'][0]['weight']=60;data['pain']['causes'][1]['weight']=50
    elif plant=='extra-field': cause['unknown']=True
    elif plant=='four-cs': data['proposal']['four_cs'].reverse();expected='proposal.four_cs'
    elif plant=='owner': data['proposal']['actions'][0]['owner']={'en':'An unlisted role','es':'Un rol no declarado'};expected='owner'
    elif plant=='source': data['headline_figures'][0]['source']='absent-source';expected='source'
    elif plant=='depth': data['pain']['paragraphs'][0]['en']='Only a few words.';expected='paragraphs'
    else: data['pain']['key_message']['en']=' '.join(['word']*31);expected='key_message'
    findings=validate();assert any(expected in line for line in findings),findings
