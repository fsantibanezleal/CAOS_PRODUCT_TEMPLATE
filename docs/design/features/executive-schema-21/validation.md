# Validation

Status: implemented and source-tested. Revised product design298fed7 preceded code; current2.1-only admission and the other owner's older-marker test remain intact.

The upstream baseline already contained2.1 admission, null-skipping sum and eight-word notes. The actual new red run failed4cases/19passed: multiple-sentence notes in EN/ES and unsupported2.1.0 suffixes were accepted. Own production delta is exactly an exact schema-title comparison and note limit1sentence/8words. No existing source/role/four-C/writing/weight/floor rule changed.

Commands used existing native Python, external TEMP/TMP setup, PYTHONDONTWRITEBYTECODE=1, explicit PYTHONUTF8=1 for reproducible diagnostics, disabled cache and unique external basetemp. Final combined upstream own3feature files plus test_view_/test_brief_ regressions:164passed,320deselected,86.04seconds. Exact adopted product3feature files:81passed,16.92seconds. Shared full check_sdd:252live requirements, exit0. The first broad selection is retained as4failed/149passed: it reported old planned-doc formats and a four-C text mismatch; after strict live-table correction and explicit Unicode verification the final selection passes. No failure was skipped or turned into success.

Actual product focused executive guard also passes under isolated native Python with UTF8mode0: no findings, unchanged input, four null shares. Actual installed shell validateExecutive returns no problems. Frontend executive/Introduction tests pass19cases including real SSR unknown-note markers with no percentage bars; TypeScript passes. Product all protected content equals captured UTF8 baseline except allowed causes/paragraph. A locale-default read in the first content rewrite was caught by the real shell validator and corrected from that baseline; no four-C threshold or protected wording was weakened. Runtime light/dark EN/ES inspection remains in the UI unit.

Source guard/test exact adoption occurred after DATAC12READY and root's source-write hold release. Own dirty-upstream delta and complete product-adoption patches are separate, preserving inherited change attribution. Other-owner test_spec_guards bytes remain unchanged. Unrelated concurrent web requirements changes are recorded and never restored. No package, shell, version, external claim, install, commit or publication changed.

| requirement | adversarial check | gate |
|---|---|---|
| ES-001 | Older, unknown and unsupported suffixed schema markers must refuse. | `tests/test_executive_schema_versions.py::test_adversarial_noncurrent_schema_markers_are_refused` |
| ES-002 | Absent, short, incomplete bilingual and multiple-sentence missing-quantification notes must fail. | `tests/test_executive_schema_versions.py::test_adversarial_unknown_weights_require_substantive_one_sentence_notes` |
| ES-003 | Boolean, zero, excessive shares and known totals plus broken four-C/role/source/writing rules must fail. | `tests/test_executive_schema_versions.py::test_adversarial_weights_and_existing_semantics_remain_strict` |
| ES-004 | Both integer and null data validate read-only; explicit null remains null instead of becoming a measured zero. | `tests/test_executive_schema_versions.py::test_adversarial_current_integer_and_unknown_data_validate_read_only` |
