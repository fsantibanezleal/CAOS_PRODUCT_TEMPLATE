"""Real archive bytes and real guard CLI; fixtures remain external and no JS runs."""
from __future__ import annotations
import base64
import gzip
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile
import pytest

ROOT=Path(__file__).resolve().parents[1]
NAME='@fixture/engine'
VERSION='1.2.3-local.1'


def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(value,encoding='utf-8')


def archive(entries):
    buffer=io.BytesIO()
    with tarfile.open(fileobj=buffer,mode='w',format=tarfile.PAX_FORMAT) as tar:
        for name,value,kind in entries:
            member=tarfile.TarInfo(name);member.mtime=0;member.type=kind
            if kind in (tarfile.SYMTYPE,tarfile.LNKTYPE): member.linkname='../outside'
            member.size=len(value) if kind==tarfile.REGTYPE else 0
            tar.addfile(member,io.BytesIO(value) if kind==tarfile.REGTYPE else None)
    return gzip.compress(buffer.getvalue(),mtime=0)


def manifest(name=NAME,version=VERSION):
    return json.dumps({'name':name,'version':version,'scripts':{'preinstall':'node index.js'}}).encode()


@pytest.fixture
def fixture_repo(tmp_path):
    root=tmp_path/'repo with spaces';(root/'frontend').mkdir(parents=True)
    target=root/'vendor/engine.tgz';target.parent.mkdir()
    spec='file:../vendor/engine.tgz'
    package={'dependencies':{NAME:spec,'react':'19.3.0'}}
    lock={'packages':{'':{'dependencies':dict(package['dependencies'])},f'node_modules/{NAME}':{'version':VERSION,'resolved':spec},'node_modules/react':{'version':'19.3.0'}}}
    write(root/'docs/design/SDD.md','## Technology and versions\n\n| component | package | version | use | alternative considered |\n|---|---|---|---|---|\n| library | '+NAME+' | '+VERSION+' | fixture | registry |\n| UI | react | 19.3.0 | fixture | none |\n')
    entries=[('package/package.json',manifest(),tarfile.REGTYPE),('package/index.js',b"require('fs').writeFileSync('EXECUTED','bad');",tarfile.REGTYPE)]
    def save(entries_override=None,raw=None):
        target.write_bytes(raw if raw is not None else archive(entries_override or entries))
        lock['packages'][f'node_modules/{NAME}']['integrity']='sha512-'+base64.b64encode(hashlib.sha512(target.read_bytes()).digest()).decode()
        write(root/'frontend/package.json',json.dumps(package));write(root/'frontend/package-lock.json',json.dumps(lock))
    save()
    return root,target,package,lock,save


def run(root):
    return subprocess.run([sys.executable,'-B',str(ROOT/'scripts/check_tech_matrix.py'),str(root)],cwd=root,capture_output=True,text=True,check=False)


def test_adversarial_exact_archive_pin_and_cli(fixture_repo):
    root,_,_,_,_=fixture_repo
    result=run(root)
    assert result.returncode==0 and '2 pinned dependencies' in result.stdout,result.stdout+result.stderr
    assert not (root/'EXECUTED').exists()
    assert not (root/'package').exists()


@pytest.mark.parametrize('plant',['bytes','missing','missing-integrity','integrity','multi-integrity','root-spec','resolved','locked-version','locked-name','manifest-name','manifest-version','bad-semver','absolute','remote','escape','non-tgz'])
def test_adversarial_tampered_archive_or_lock_is_refused(fixture_repo,plant):
    root,target,package,lock,save=fixture_repo;entry=lock['packages'][f'node_modules/{NAME}']
    if plant=='bytes': target.write_bytes(target.read_bytes()+b'tamper')
    elif plant=='missing': target.unlink()
    elif plant=='missing-integrity': del entry['integrity'];write(root/'frontend/package-lock.json',json.dumps(lock))
    elif plant=='integrity': entry['integrity']='sha512-'+base64.b64encode(bytes(64)).decode();write(root/'frontend/package-lock.json',json.dumps(lock))
    elif plant=='multi-integrity': entry['integrity']+=' '+entry['integrity'];write(root/'frontend/package-lock.json',json.dumps(lock))
    elif plant=='root-spec': package['dependencies'][NAME]='file:../vendor/other.tgz';write(root/'frontend/package.json',json.dumps(package))
    elif plant=='resolved': entry['resolved']='file:../vendor/other.tgz';(target.parent/'other.tgz').write_bytes(target.read_bytes());write(root/'frontend/package-lock.json',json.dumps(lock))
    elif plant=='locked-version': entry['version']='1.2.4';write(root/'frontend/package-lock.json',json.dumps(lock))
    elif plant=='locked-name': entry['name']='other';write(root/'frontend/package-lock.json',json.dumps(lock))
    elif plant in {'manifest-name','manifest-version','bad-semver'}:
        version='1.2.4' if plant=='manifest-version' else '01.2.3' if plant=='bad-semver' else VERSION
        if plant=='bad-semver': entry['version']=version
        save([('package/package.json',manifest('other' if plant=='manifest-name' else NAME,version),tarfile.REGTYPE)])
    else:
        spec={'absolute':'file:'+target.as_posix(),'remote':'file:https://remote.invalid/a.tgz','escape':'file:../../outside.tgz','non-tgz':'file:../vendor/engine.zip'}[plant]
        if plant=='non-tgz': (target.parent/'engine.zip').write_bytes(target.read_bytes())
        package['dependencies'][NAME]=spec;lock['packages']['']['dependencies'][NAME]=spec;entry['resolved']=spec
        write(root/'frontend/package.json',json.dumps(package));write(root/'frontend/package-lock.json',json.dumps(lock))
    result=run(root)
    assert result.returncode==1 and NAME in result.stdout,result.stdout+result.stderr


@pytest.mark.parametrize('plant',['symlink','hardlink','traversal','absolute','backslash','duplicate','case-collision','missing-json','invalid-json','duplicate-json-keys','metadata-list','trailing-tar','invalid-gzip'])
def test_adversarial_archive_structure_is_inspected_without_execution(fixture_repo,plant):
    root,_,_,_,save=fixture_repo
    entries=[('package/package.json',manifest(),tarfile.REGTYPE),('package/index.js',b"throw Error('must never execute');",tarfile.REGTYPE)]
    if plant in {'symlink','hardlink'}: entries.append(('package/redirect',b'',tarfile.SYMTYPE if plant=='symlink' else tarfile.LNKTYPE))
    elif plant in {'traversal','absolute','backslash'}: entries.append(({'traversal':'package/../outside','absolute':'/outside','backslash':'package\\outside'}[plant],b'bad',tarfile.REGTYPE))
    elif plant in {'duplicate','case-collision'}: entries.append(('package/package.json' if plant=='duplicate' else 'package/PACKAGE.JSON',manifest(),tarfile.REGTYPE))
    elif plant=='missing-json': entries=entries[1:]
    elif plant=='invalid-json': entries[0]=('package/package.json',b'{',tarfile.REGTYPE)
    elif plant=='duplicate-json-keys': entries[0]=('package/package.json',b'{"name":"bad","name":"@fixture/engine","version":"1.2.3-local.1"}',tarfile.REGTYPE)
    elif plant=='metadata-list': entries[0]=('package/package.json',b'[]',tarfile.REGTYPE)
    if plant=='trailing-tar': save(raw=gzip.compress(gzip.decompress(archive(entries))+b'X'*512,mtime=0))
    elif plant=='invalid-gzip': save(raw=b'not a gzip stream')
    else: save(entries)
    result=run(root)
    assert result.returncode==1 and NAME in result.stdout,result.stdout+result.stderr
    assert not (root/'EXECUTED').exists() and not (root/'package').exists()


def test_adversarial_redirected_directory_is_refused(fixture_repo,tmp_path):
    root,target,_,_,_=fixture_repo
    outside=tmp_path/'external-vendor';assert target.parent.resolve().is_relative_to(tmp_path.resolve()) and outside.resolve().is_relative_to(tmp_path.resolve())
    target.parent.rename(outside)
    try: (root/'vendor').symlink_to(outside,target_is_directory=True)
    except OSError:
        if os.name!='nt': raise
        result=subprocess.run(['cmd','/c','mklink','/J',str(root/'vendor'),str(outside)],capture_output=True,text=True)
        assert result.returncode==0,result.stdout+result.stderr
    result=run(root)
    assert result.returncode==1 and 'redirect' in result.stdout.lower(),result.stdout+result.stderr


def load_guard(root,monkeypatch):
    monkeypatch.setattr(sys,'argv',['check_tech_matrix.py'])
    spec=importlib.util.spec_from_file_location('tested_vendor_guard',ROOT/'scripts/check_tech_matrix.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    monkeypatch.setattr(module,'ROOT',root);monkeypatch.setattr(module,'SDD',root/'docs/design/SDD.md')
    return module


@pytest.mark.parametrize('limit',['MAX_ARCHIVE_BYTES','MAX_TAR_BYTES','MAX_ARCHIVE_MEMBERS','MAX_MEMBER_BYTES','MAX_MANIFEST_BYTES'])
def test_adversarial_resource_limits_refuse_before_unbounded_parsing(fixture_repo,monkeypatch,limit):
    root,_,_,_,_=fixture_repo;module=load_guard(root,monkeypatch)
    assert hasattr(module,limit),f'Missing actual archive inspection budget {limit}'
    monkeypatch.setattr(module,limit,1)
    findings=[];module.node_pins(findings)
    assert findings and NAME in '\n'.join(findings) and 'limit' in '\n'.join(findings).lower(),findings


def test_adversarial_registry_pin_and_wrong_version_refusal_remain(fixture_repo):
    root,_,package,lock,_=fixture_repo
    del package['dependencies'][NAME];del lock['packages']['']['dependencies'][NAME];del lock['packages'][f'node_modules/{NAME}']
    write(root/'frontend/package.json',json.dumps(package));write(root/'frontend/package-lock.json',json.dumps(lock))
    path=root/'docs/design/SDD.md';path.write_text(path.read_text().replace('| library | '+NAME+' | '+VERSION+' | fixture | registry |\n',''))
    assert run(root).returncode==0
    lock['packages']['node_modules/react']['version']='19.2.0';write(root/'frontend/package-lock.json',json.dumps(lock))
    result=run(root);assert result.returncode==1 and 'does not satisfy' in result.stdout,result.stdout

@pytest.mark.parametrize('plant',['nonfinite-json','linked-lock'])
def test_adversarial_nonstandard_manifest_or_linked_lock_is_not_a_regular_archive_pin(fixture_repo,plant):
    root,_,_,lock,save=fixture_repo
    if plant=='nonfinite-json':
        raw=b'{"name":"@fixture/engine","version":"1.2.3-local.1","extra":NaN}'
        save([('package/package.json',raw,tarfile.REGTYPE)])
    else:
        lock['packages'][f'node_modules/{NAME}']['link']=True
        write(root/'frontend/package-lock.json',json.dumps(lock))
    result=run(root)
    assert result.returncode==1 and NAME in result.stdout,result.stdout+result.stderr
