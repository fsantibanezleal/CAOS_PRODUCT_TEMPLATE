# Verified repository-contained npm archives

Status: live

| ID | Requirement | Gate |
|---|---|---|
| VP-001 | A local file dependency SHALL be a pin only when its package spec matches the lock root, its resolved local target is identical, and one canonical SHA512 integrity token verifies the actual archive bytes. | `tests/test_vendor_dependency_pins.py::test_adversarial_exact_archive_pin_and_cli` |
| VP-002 | Archive resolution SHALL refuse absolute, remote, escaping, redirected, missing and non-tgz paths. Archive metadata SHALL match dependency and lock identity/version with valid SemVer. | `tests/test_vendor_dependency_pins.py::test_adversarial_tampered_archive_or_lock_is_refused` |
| VP-003 | Inspection SHALL bound compressed bytes, inflated tar bytes, members, member bytes and package metadata; SHALL refuse malformed archives, unsafe names, links and duplicate metadata; SHALL never extract or execute package code. | `tests/test_vendor_dependency_pins.py::test_adversarial_archive_structure_is_inspected_without_execution` |
| VP-004 | Normal registry, alias, range, override and Python pin behavior SHALL remain unchanged. The SDD table SHALL contain the verified archive version rather than its file path. | `tests/test_vendor_dependency_pins.py::test_adversarial_registry_pin_and_wrong_version_refusal_remain` |
