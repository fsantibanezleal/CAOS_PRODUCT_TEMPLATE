import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("ci_local", Path(__file__).resolve().parents[1] / "scripts/ci_local.py")
assert SPEC and SPEC.loader
CI = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CI)


@pytest.mark.parametrize(("remote", "expected"), [
    ("https://github.com/fsantibanezleal/CAOS_PRODUCT_TEMPLATE.git", "fsantibanezleal/CAOS_PRODUCT_TEMPLATE"),
    ("git@github.com:owner/product.git", "owner/product"),
    ("ssh://git@github.com/owner/product", "owner/product"),
    ("https://github.com.evil.example/owner/product", ""),
    ("https://github.com/owner/product?token=x", ""),
    ("/local/repository", ""),
])
def test_github_repository(remote, expected):
    assert CI.github_repository(remote) == expected


PAGES = ("github.ref == 'refs/heads/main' && (github.repository != 'fsantibanezleal/CAOS_PRODUCT_TEMPLATE' "
         "|| vars.CAOS_TEMPLATE_WEBSITE_DELIVERY == 'true')")


@pytest.mark.parametrize(("branch", "repository", "website", "expected"), [
    ("task", "owner/product", "true", False),
    ("main", "fsantibanezleal/CAOS_PRODUCT_TEMPLATE", "", False),
    ("main", "fsantibanezleal/CAOS_PRODUCT_TEMPLATE", "true", True),
    ("main", "owner/product", "", True),
])
def test_pages_condition(branch, repository, website, expected):
    assert CI.evaluate_condition(PAGES, {
        "github.ref": f"refs/heads/{branch}", "github.repository": repository,
        "vars.CAOS_TEMPLATE_WEBSITE_DELIVERY": website,
    }) is expected


def test_unknown_condition_fails_closed():
    with pytest.raises(ValueError):
        CI.evaluate_condition("github.ref == 'main' || unknown.value == 'true'", {"github.ref": "main"})
