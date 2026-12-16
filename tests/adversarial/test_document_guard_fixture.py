"""Real subprocess controls prove the bounded generic fixture still validates documents."""
from pathlib import Path
import pytest
from planting import ROOT, document_guard_tree, guard


def test_bounded_document_fixture_validates_all_four_admitted_json_documents(tmp_path: Path):
    repo = document_guard_tree(tmp_path / "repo")
    for rel in ("scripts/check_documents.py", "scripts/check_contracts.py", "tests/contracts/contract_schemas.py"):
        assert (repo / rel).read_bytes() == (ROOT / rel).read_bytes()
    result = guard(repo, "check_documents.py")
    assert result.returncode == 0 and result.stdout.strip() == "documents: 4 valid", result.stdout


@pytest.mark.parametrize("rel", ["data/derived/guard/trace.json", "docs/contracts/fixtures/data/derived/guard/trace.json"])
def test_bounded_fixture_rejects_schema_defects_in_root_and_provider(tmp_path: Path, rel: str):
    repo = document_guard_tree(tmp_path / "repo")
    (repo / rel).write_text('{"values":["not numeric"]}', encoding="utf-8")
    result = guard(repo, "check_documents.py")
    assert result.returncode == 1 and rel in result.stdout, result.stdout
    assert "[guard-trace] values/0:" in result.stdout and "not of type 'number'" in result.stdout, result.stdout


def test_bounded_fixture_rejects_an_unclaimed_json_hole(tmp_path: Path):
    repo = document_guard_tree(tmp_path / "repo")
    (repo / "data/derived/unclaimed.json").write_text('{}', encoding="utf-8")
    result = guard(repo, "check_documents.py")
    assert result.returncode == 1 and "data/derived/unclaimed.json: covered by no row" in result.stdout, result.stdout
