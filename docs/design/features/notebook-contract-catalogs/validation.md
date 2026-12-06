# Adversarial validation

The fixture uses the ordinary product layout and real depth CLI in a subprocess. The red run of `test_requires_additional_catalog_coverage_in_both_languages` showed the previous guard exiting 0 when an additional-catalog contract was unmapped. The final template suite passed 61 cases, including a focused rerun of the 13 new cases. The management reference suite passed 17 cases. Both revised checkers also passed against the actual SoftQP two-catalog tree. The source tests and fixture inputs establish checker behavior. Independent review and release have separate evidence.

| requirement | adversarial check | gate |
| --- | --- | --- |
| NCC-001 | Delete the default catalog from an unannotated fixture and require the check to name the missing path. The committed unannotated example stays admissible. | `tests/adversarial/test_check_notebook_depth.py::test_adversarial_inventory_admission` |
| NCC-002 | Supply null or empty paths, omit the default, repeat it, escape the checkout or point to an absent second catalog. All malformed declarations must refuse. | `tests/adversarial/test_check_notebook_depth.py::test_contract_catalog_manifest_refuses_invalid_inventory` |
| NCC-003 | Hide the second inventory in a comment, fence or hidden HTML element and then plant an external or absent schema path in otherwise visible input. | `tests/adversarial/test_check_notebook_depth.py::test_additional_contract_inventory_must_be_visible`, `tests/adversarial/test_check_notebook_depth.py::test_additional_contract_catalog_refuses_bad_schema_or_reused_id` |
| NCC-004 | Assign the default `trace` ID to a second-catalog schema and require a cross-catalog collision. | `tests/adversarial/test_check_notebook_depth.py::test_additional_contract_catalog_refuses_bad_schema_or_reused_id` |
| NCC-005 | Remove the mapping for an additional-only ID, restore it to establish a positive control, then delete the Spanish target. Both removals must refuse with contract-specific findings. | `tests/adversarial/test_check_notebook_depth.py::test_requires_additional_catalog_coverage_in_both_languages` |
| NCC-006 | Plant notebook code that would raise and pipeline code that would create a canary on import. The isolated static guard must execute neither. | `tests/adversarial/test_check_notebook_depth.py::test_adversarial_static_cli_refuses_bad_notebook_without_execution` |
