# Validation

Status: implemented and source-tested; real product promotion is a separate integration gate.

Requirements/design were written before code. Canonical product requirement was already committed607be6b756840aacfbec0762fece885990910a06. The initial new fixture run exited1 with10failed/6passed: custom admission wrongly required old shipped glob matches and an untrained slot, and invalid checker/validator configuration was accepted by enumeration.

Native interpreter E:/_venvs/clustering-workbench/Scripts/python.exe, external TEMP/TMP D:/_Temp/clustering-workbench/setup, PYTHONDONTWRITEBYTECODE=1, pytest cache disabled and unique external basetemp directories:

- `python -B -m pytest -o addopts= -q -p no:cacheprovider tests/test_custom_stage_inventory.py tests/test_local_bootstrap.py --basetemp <external>/pytest-template-final`: exit0,25passed (18new plus all7existing bootstrap regressions).
- Added an explicit dishonest-availability plant, then `python -B -m pytest -o addopts= -q -p no:cacheprovider tests/test_custom_stage_inventory.py --basetemp <external>/pytest-template-dishonesty`: exit0,19passed.
- Exact workflow/test adoption into the product, with the same19-case command and distinct external basetemp: exit0,19passed.

Real validate_stage executes actual read-only fixture checker/validator subprocesses. Tests reject missing required payload, missing/blank checker, missing/empty validators, absent scripts, exit23/29 failures, false available state despite attempted exception, unknown payload, altered source/catalog/payload/version. Default catalog expansion plus missing/training exceptions and partial requirements remain tested. The workflow AST outside required_paths and every source line after the new custom branch are unchanged; atomic promotion and all identity/version checks are preserved. Nine pre-existing dirty files remain byte-identical. No product producer/config/data mutation, environment install, commit, version change or publication occurred.

Source and exact adoption receipt/patch live under D:/_Temp/clustering-workbench/setup/stage-inventory-20261130. Root independently reviews; the producer owner executes the real product transaction. These fixtures do not establish scientific campaign or whole-product acceptance.


| requirement | adversarial check | gate |
|---|---|---|
| CSI-001 | Old catalog matches and an untrained optional slot must not become mandatory in a valid custom stage. | `tests/test_custom_stage_inventory.py::test_adversarial_custom_stage_executes_real_guards_without_old_glob_payload` |
| CSI-002 | Missing, blank or malformed checker and validator declarations are planted and must refuse. | `tests/test_custom_stage_inventory.py::test_adversarial_custom_inventory_requires_checker_and_validators` |
| CSI-003 | A missing mandatory file, absent guard, failed guard, false availability and unknown payload each refuse. | `tests/test_custom_stage_inventory.py::test_adversarial_actual_guard_failures_and_missing_required_are_refused` |
| CSI-004 | Default glob expansion, missing/training exceptions and partial/explicit requirements are refuted by changed inventories. | `tests/test_custom_stage_inventory.py::test_adversarial_default_inventory_retains_catalog_expansion_and_exceptions` |
| CSI-005 | Source, catalog, payload and version changes after sealing must refuse admission. | `tests/test_custom_stage_inventory.py::test_adversarial_custom_stage_identity_and_versions_remain_checked` |

Live-gate convergence: requirement/validation tables and adversarial test names now satisfy the strict template format without an allowlist. Final combined upstream164 tests and product81 tests passed, including this feature; full shared SDD reports252live requirements with real gates. Earlier receipts remain as historical pre-convergence artifacts.
