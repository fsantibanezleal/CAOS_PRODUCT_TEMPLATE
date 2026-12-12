# Validation

Status: implemented and locally adopted; independent review and whole-product acceptance remain separate.

Product RA005 was committed311d1190928fe67a1e05923a3002d7f677353873; generic requirements/design preceded code. Initial actual CLI acceptance test failed (exit1) because file: archives were unsupported. Later two real refusal plants exposed acceptance of nonfinite JSON and a linked lock entry; both failed before hardening and passed afterward.

Native Python, external TEMP/TMP D:/_Temp/clustering-workbench/setup, PYTHONDONTWRITEBYTECODE=1, no pytest cache, distinct external basetemp:

- `python -B -m pytest -o addopts= -q -p no:cacheprovider tests/test_vendor_dependency_pins.py tests/test_spec_guards.py -k "vendor_dependency or tech_" --basetemp <external>/pytest-final-template`: exit0,93passed (39archive +54existing matrix/Python/range/override cases),348deselected.
- `python -B -m pytest -o addopts= -q -p no:cacheprovider tests/adversarial/test_guard_gaps_0_09_0.py -k alias --basetemp <external>/pytest-alias`: exit0,5passed,10deselected.
- Exact adopted product `tests/test_vendor_dependency_pins.py`: exit0,39passed. Product guard CLI: exit0,41pins/table consistent.

The true product archive is295847bytes, inflated tar1064960bytes,28members, package @fasl-work/caos-app-shell0.27.0-clustering.1/private true/MIT. Actual lock SHA512 verifies these actual bytes; archive SHA2566a708d10b9f413ff601ca28afca76d08eb0f512ad6d9fbe61ea91523e70c20f9. No registry spec was substituted and no code/member was executed or materialized.

Tests cover lock root/target/integrity/name/version, missing files/integrity, path escape/absolute/remote/non-tgz/actual directory redirect, malformed JSON/gzip, links/traversal/duplicate and case-colliding members, nonstandard numeric constants, hidden trailing tar data, size/member limits and unchanged registry refusal. All existing functions except the explicit node_pins branch retain identical ASTs. Twelve of14initialdirty/prior-unit files remain hash-identical. CHANGELOG.md and docs/design/SDD.md changed concurrently outside this unit; their observed before/after hashes are retained, and neither was touched or restored by this unit. Branch and HEAD remain unchanged. No dependency/archive/version/SDD edits, installs, commits or publication occurred. Product source guard adoption followed DATAC12READY; older external stage receipts are historical and require fresh admission for reuse.

External scoped patch, before bytes, logs, product-archive-proof.json and adoption-receipt.json are under D:/_Temp/clustering-workbench/setup/vendor-pins-20261130. Root independently reviews the exact source and retains the final integration/release gate.


| requirement | adversarial check | gate |
|---|---|---|
| VP-001 | Altered actual bytes, missing integrity, changed lock root and changed resolved target must refuse. | `tests/test_vendor_dependency_pins.py::test_adversarial_exact_archive_pin_and_cli` |
| VP-002 | Absolute, remote, escaping and redirected paths plus identity/version mismatch must refuse. | `tests/test_vendor_dependency_pins.py::test_adversarial_tampered_archive_or_lock_is_refused` |
| VP-003 | Malformed archives, links, traversal, duplicate metadata, nonfinite JSON and bounded-resource plants must refuse without execution. | `tests/test_vendor_dependency_pins.py::test_adversarial_archive_structure_is_inspected_without_execution` |
| VP-004 | An ordinary exact registry pin passes and a wrong locked version remains rejected. | `tests/test_vendor_dependency_pins.py::test_adversarial_registry_pin_and_wrong_version_refusal_remain` |

Live-gate convergence: requirement/validation tables and adversarial test names now satisfy the strict template format without an allowlist. Final combined upstream164 tests and product81 tests passed, including this feature; full shared SDD reports252live requirements with real gates. Earlier receipts remain as historical pre-convergence artifacts.
