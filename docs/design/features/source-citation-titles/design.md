# Filename-only source citations

An otherwise valid executive source currently accepts README.md as its title.
The Python and shell helpers check file numbers and PDF labels but do not cover
other filename-only values. This is a semantic defect; the JSON schema and source
URL protocol do not change.

Append the same non-global whole-value regular expression to the existing file
citation patterns. Trim the value before matching. Recognize common document,
data, figure, archive, configuration and programming-language extensions with
Unicode basenames and slash/backslash paths. Exclude values beginning HTTP/HTTPS
from this additional pattern. Preserve the existing written-URL PDF exception,
file-number rules and sentence/word limits. Descriptive publication titles,
including Node.js documentation, do not match the whole-value filename rule.
The bounded expression does not claim to identify every possible filesystem name.

The test uses actual current product content, installed schema and illustrations
copied to an external pytest fixture. Check that real baseline before planting
filenames in each language and field. Positive and legacy-negative controls
prevent a blanket rejection or a relaxation of the old rules. The template must
be released and adopted before consumer completion; copying an override into one
consumer is insufficient.
