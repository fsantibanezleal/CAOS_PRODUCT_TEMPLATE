"""Real executive source fixture and preserved publication/URL controls."""

import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = "frontend/node_modules/@fasl-work/caos-app-shell/src/content/executive.schema.json"
FILENAMES = [
    "README.md", "benchmark.csv", "data.json", "experiment.ipynb", "method.tex",
    "CITATION.cff", "worker.py", "index.tsx", "reference.html", "figure.svg",
    "docs/métricas.yaml", "C:\\reports\\clustering.xlsx", " ./source/solver.rs ",
]
PUBLICATIONS = [
    "Robust Correlation Clustering", "Data-aware clustering, version 3.4",
    "Node.js documentation", "Agrupamiento con información parcial",
    "https://example.org/paper.pdf", "https://example.org/reference.html",
    "https://example.org/README.md", "See https://example.org/paper.pdf",
]


@pytest.fixture
def actual_executive(tmp_path, monkeypatch):
    tree = tmp_path / "actual executive fixture"
    schema = tree / SCHEMA
    schema.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / SCHEMA, schema)
    original = json.loads((ROOT / "content/executive.json").read_text(encoding="utf-8"))
    for illustration in original["illustrations"].values():
        names = [illustration["file"]] if isinstance(illustration["file"], str) else illustration["file"].values()
        for name in names:
            destination = tree / "frontend/public" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / "frontend/public" / name, destination)
    monkeypatch.setattr(sys, "argv", ["check_sdd.py"])
    spec = importlib.util.spec_from_file_location("tested_source_citations", ROOT / "scripts/check_sdd.py")
    guard = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(guard)
    monkeypatch.setattr(guard, "ROOT", tree)
    document = tree / "content/executive.json"
    document.parent.mkdir(parents=True)

    def validate(data):
        document.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        before = hashlib.sha256(document.read_bytes()).hexdigest()
        findings = guard.executive_findings()
        assert hashlib.sha256(document.read_bytes()).hexdigest() == before
        return findings

    assert validate(original) == []
    return original, validate, guard


def test_adversarial_filename_only_titles_and_notes_are_refused(actual_executive):
    original, validate, _ = actual_executive
    for filename in FILENAMES:
        for language in ("en", "es"):
            for field in ("title", "note"):
                planted = copy.deepcopy(original)
                planted["sources"][0][field][language] = filename
                path = f"sources[0].{field}.{language}"
                findings = validate(planted)
                assert any(path in finding and "file name" in finding for finding in findings), (path, filename, findings)


def test_adversarial_publication_and_url_controls_still_pass(actual_executive):
    original, validate, _ = actual_executive
    for publication in PUBLICATIONS:
        for language in ("en", "es"):
            data = copy.deepcopy(original)
            data["sources"][0]["title"][language] = publication
            assert validate(data) == [], (language, publication)


def test_adversarial_source_helper_retains_the_existing_rules(actual_executive):
    _, _, guard = actual_executive
    for text in FILENAMES + ["file 7", "archivo 7", "a.pdf", "Published on 3 August 2026"]:
        assert guard.source_text_problems(text), text
    for text in PUBLICATIONS:
        assert guard.source_text_problems(text) == [], text
    assert guard.source_text_problems(" ".join(["word"] * 31))
    assert guard.source_text_problems("Page four. Table two.", 1)
