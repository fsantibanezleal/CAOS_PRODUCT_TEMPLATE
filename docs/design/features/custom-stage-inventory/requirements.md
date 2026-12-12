# Custom-provider staged inventory

Status: live

| ID | Requirement | Gate |
|---|---|---|
| CSI-001 | WHEN readiness_provider is configured, THE local workflow SHALL require exactly the configured required inventory rather than expanding old shipped catalog document globs. | `tests/test_custom_stage_inventory.py::test_adversarial_custom_stage_executes_real_guards_without_old_glob_payload` |
| CSI-002 | WHEN custom inventory admission lacks a nonempty readiness_check or validators list, THE local workflow SHALL refuse admission before delegating content validation. | `tests/test_custom_stage_inventory.py::test_adversarial_custom_inventory_requires_checker_and_validators` |
| CSI-003 | WHEN mandatory payload is absent, or the real checker or validators fail, THE stage SHALL be refused with the executed failure preserved. | `tests/test_custom_stage_inventory.py::test_adversarial_actual_guard_failures_and_missing_required_are_refused` |
| CSI-004 | WHEN no custom provider is configured, THE required-path expansion and missing/training readiness exceptions SHALL retain their existing behavior; partial boundaries SHALL still require their documents. | `tests/test_custom_stage_inventory.py::test_adversarial_default_inventory_retains_catalog_expansion_and_exceptions` |
| CSI-005 | THE change SHALL preserve source/metadata/payload identity, version stamps, custom readiness execution, all validators and atomic promotion; no file or availability state SHALL be fabricated. | `tests/test_custom_stage_inventory.py::test_adversarial_custom_stage_identity_and_versions_remain_checked` |
