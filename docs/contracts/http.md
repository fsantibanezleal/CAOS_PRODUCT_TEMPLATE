# Dormant HTTP contract

The HTTP contract is independent of the product release version. The template's
transport is2.0.0, recorded by `HTTP_CONTRACT_VERSION`, the api catalog row, the
OpenAPI `info.version` and the version lock. Product `VERSION` describes the build
that produced scientific artifacts. A consumer maintains its own HTTP history;
adopting this factory does not create another reader or catalog row.

## Version history

| Version | Meaning |
|---|---|
| 1.0.0 | Six dormant GET operations. Its documented readiness response changed the static api row to available in memory. Older direct helpers returned optional values and exposed filename-specific read failures; artifact enumeration could suppress unreadable manifests. These behaviors are historical expectations, not the current service contract. |
| 2.0.0 | Immutable original-byte readiness, per-app fixed roots and explicit adapters, strict bounded JSON/schema/semantic admission, complete artifact inventory, typed sanitized errors and actual-route metadata. Declared unavailable data returns503; unknown404 requires decidable membership. |

The underlying params-record1, index2, manifest4, trace1, surrogate-model1 and
readiness1 schema files and versions remain unchanged. The template keeps seven
catalog rows and six readiness entries: the producer deliberately omits the
readiness self-row. Historical migration tests compare the old expected overlay
with the actual immutable response for the same input; they do not claim to run
an old implementation.

## Operations and failures

The six operations are `/health`, `/healthz`, `/api/cases`,
`/api/cases/{case_id}/manifest`, `/api/artifacts/{rel_path}` and `/api/readiness`.
Health means only that this process answers. A200 readiness response preserves
every committed partial/provider/stale/training/missing state and its reason; it
does not establish scientific acceptance or upgrade the dormant api row.

Data operations document200/404/405/422/503/default500. Health documents200/405/422
and default500.405 preserves `Allow`;422 and unexpected500 use a fixed detail
message.503 carries the declared missing-state body with a bilingual reason.
No absolute path or raw exception crosses this boundary. Undeclared docs,
public OpenAPI, CORS preflight and slash-redirect routes are disabled.

A valid index lets a direct manifest request remain independent of other
manifests. An artifact lookup validates every indexed manifest before deciding
membership: one unreadable or inconsistent member makes the artifact inventory
unavailable503. It is not silently dropped to manufacture404. Once membership is
complete, an unknown artifact is404 and a declared missing artifact is503.

## Delivery and source contracts

The factory captures one root and trusted product adapter per app. Portable
relative paths, regular-file/no-symlink/reparse checks, bounded descriptor reads,
strict UTF8/JSON and the actual local2020-12 schemas precede delivery. Default
bounds are1MiB for index/readiness,64KiB per manifest,20MiB per artifact,16MiB
aggregate manifest inventory,1,024 cases,4,096 declarations,512 path characters
and depth128. These limits do not claim measured latency or concurrency.

Unsafe integer tokens and nonfinite numbers are refused. Finite large floats
remain legitimate generic numbers. Integer-only schema nodes gain an effective
safe-integer envelope, including under combinators and negation; a mixed
integer/number union retains its number branch. Original schema files remain
the source, with the effective policy visible in metadata. Named anchors,
resource boundaries and dynamic-reference semantics remain intact.

The default manifest4 requires byte counts and defines no SHA field. Another
explicit adapter may require digests or plural declarations; the service verifies
only the integrity metadata that version declares, before parse/schema work.
Admitted JSON is returned as original bytes. A gzip response decompresses to
those bytes; its compressed transfer is not the declared stored-file digest.

## Reproducible metadata and types

`python scripts/export_dormant_openapi.py` captures the actual factory's mounted
operations and schema components. Its documentary `x-caos-source-schemas` rows
record actual adapter roles/components, safe relative contract paths and
LF-normalized SHA256. They are currency/provenance bookkeeping, not execution or
semantic attestation. The mandatory exercised `--check` independently compares
the current real app and source bindings with the committed document, catching
hand-edited metadata even when its source hashes still match.

The existing TypeScript bridge verifies source currency before producing types.
Its separate static projection resolves registered resource IDs, nested IDs,
named anchors and JSONPointers, relocates static refs/definitions with collision
refusal, and preserves literal instance data. The raw OpenAPI and runtime schema
resources are never flattened for this purpose. An actual schema-node
`$dynamicRef` is explicitly unsupported by this static type projection and must
fail before output; a literal data field with that spelling remains data.
Generated TypeScript expresses structural shapes, not every numeric bound,
pattern or conditional validation rule. Actual JSON Schema/runtime validation
remains authoritative. Compiler-negative tests and real generation/currency
checks are required in addition to runtime assertions.

## Readiness reproduction

Bake readiness uses the existing pure metadata producer; stamping it does not
rebake traces, train a model or establish new scientific evidence. The labelled
provider fixture uses `python scripts/stamp_provider_readiness.py`: row versions
and catalog digest are synchronized while authored product version, provider
states, provenance and reasons remain intact. `--check` refuses stale metadata
without writing. An available api row or inconsistent structural-provider state
is refused rather than repaired into a successful availability claim.


## Current errors and request semantics

ErrorBody and NotFoundBody contain a required scalar English detail string. Only503 UnavailableBody carries a bilingual reason. Unsupported methods preserve Allow: GET; HEAD has the empty HTTP body. Query fields that no operation declares are ignored by this version, and Range does not provide partial JSON: a valid request still returns the full200 representation without Content-Range. These statements require actual route tests; metadata shape alone is insufficient.

A generated declaration can be stale while the input schema contract is unchanged. HTTP2 includes405,422 and default error responses on every operation; the generated types must include those bodies and their ErrorBody component. Refresh stale declarations through the actual source-verified generator, preserve complete source/dependency/output currency and network/cleanup evidence, and run the actual compiler with all status and used negative-value assertions. Hand-written aliases or casts cannot repair stale generated types. Historical HTTP1 generated bytes remain evidence of the currency gap, not a compatible current output.

The source-only receipt/collector contracts and structural tests do not prove actual resident memory, representative latency or no side effects. The separate measurement command and independently qualified fixed-self provider must record real cold/warm/encoding/copy/memory costs, all failed and unavailable results, and source/data identities before release. No concurrency claim follows from serial30warm observations.
