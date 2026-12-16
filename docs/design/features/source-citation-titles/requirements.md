# Source citation titles

Status: live

| ID | Requirement | Gate |
|---|---|---|
| SC-001 | WHEN a source title or note is a common filename or local path, THE executive guard SHALL refuse it in EN and ES while retaining the valid source URL and all other source data unchanged. | `tests/adversarial/test_executive_source_filenames.py::test_adversarial_filename_only_titles_and_notes_are_refused` |
| SC-002 | WHEN a source gives a descriptive publication title, a scientific version string or a direct HTTPS paper/resource URL, THE guard SHALL retain its existing source acceptance and writing limits. | `tests/adversarial/test_executive_source_filenames.py::test_adversarial_publication_and_url_controls_still_pass` |
| SC-003 | THE filename-only semantic rule SHALL agree with the shell semantic/rendered guards for the same bounded extension set without accepting file-number or bare PDF citations. | `tests/adversarial/test_executive_source_filenames.py::test_adversarial_source_helper_retains_the_existing_rules` |
