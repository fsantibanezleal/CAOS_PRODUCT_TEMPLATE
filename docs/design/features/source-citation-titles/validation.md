# Adversarial validation

| requirement | adversarial check | gate |
|---|---|---|
| SC-001 | Start with valid actual source content, then plant document/data/code basenames, Unicode paths and Windows paths in each language and source field, keeping the genuine URL unchanged; require findings at that field. | `tests/adversarial/test_executive_source_filenames.py::test_adversarial_filename_only_titles_and_notes_are_refused` |
| SC-002 | Keep real content valid with ordinary publication titles, version3.4, bilingual text and direct HTTPS PDF/HTML/Markdown URLs; retain the writing controls. | `tests/adversarial/test_executive_source_filenames.py::test_adversarial_publication_and_url_controls_still_pass` |
| SC-003 | Retain file7/archivo7, bare PDF and publication-date refusal beside real-resource URL acceptance; compare the bounded samples against the separately tested shell implementation. | `tests/adversarial/test_executive_source_filenames.py::test_adversarial_source_helper_retains_the_existing_rules` |
