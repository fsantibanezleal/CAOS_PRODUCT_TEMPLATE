# Design

Canonical product pre-code requirement: CAOS_ClusterWorkbench docs/design/features/research-admission/staged-requirements.md, committed607be6b. The reusable capability contains no product-specific data paths or science.

required_paths already starts with the explicit required list. For the explicit custom-provider branch only, validate that readiness_check is a nonblank script string and validators is a nonempty list, then return that inventory. The default branch remains byte-for-byte unchanged below that branch: current catalog globs are expanded against the shipped tree and readiness_exceptions can omit only missing/training document slots.

This delegates inventory/content semantics to actual existing checked product interfaces; it does not waive validation. validate_stage continues checking the original source identity, exact payload hashes, metadata, version stamps and required inventory, invokes the actual custom readiness checker and each configured validator, then rechecks admission identity. promote remains unchanged and owns its atomic transaction. A model slot can be absent only when those guards accept its honest missing state; catalog patterns alone cannot cause old instances or an untrained optional slot to become required in a custom stage.

Tests use external generic fixture repositories and real subprocess guard scripts. They prove successful guard execution, absent required/checker/validator refusal, broken checker and validator propagation, unknown payload refusal, source/catalog/payload/version tamper refusal and unchanged default inventory expansion. No environment installation, frontend build or actual scientific artifact is represented by a fixture.
