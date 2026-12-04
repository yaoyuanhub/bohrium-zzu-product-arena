# Fields and identifiers

Keep `case_id` exactly as given, including its JSON type. Use `contract.json` and the task to identify required keys, schemas, states, filenames and language. Build projects `findings`, `evidence`, `sources`, `status`, `uncertainty` and `changes`; the common aliases `claims`, `assertions`, `references`, `limitations` and `evidence_table` map to their canonical fields. Use `--exact-fields` to close a field table. `--fields` overlays answer and task-specific fields; `--result` takes a full candidate which must pass the same checks.

## Draft

| Field | Value |
| --- | --- |
| `local_id` | Unique batch-local label across the case, such as `median`. Answer references use `@median`. |
| `subject`, `relation`, `object`, `statement` | One proposition. Use [relations.json](../relations.json) and provide `original_relation` when the original predicate needs to be retained. |
| `qualifiers` | Object for population, setting, time, endpoint, units, denominator, comparator, attribution and other meaningful boundaries. |
| `interpretation` | `reported`, `derived`, `hypothesis` or `disputed`. |
| `basis`, `confidence` | A short reason grounded in the material; `high`, `moderate` or `low`. |
| `evidence` | One or more uses with role `support`, `context` or `counter`, plus optional `purpose` and `evidence_type`. |
| `measurement` | `value`, `unit`, `evidence` and optional `unit_evidence`, where positions start at 1. Use an empty unit for an explicitly unitless quantity. |
| `derivation` | `operation`, `target`, `reference`, `value`, `unit`, and optional `decimals`. Each operand uses the measurement shape. |
| `table_selection` | `file` and `selector` for a frequency table. The compiled record contains the exact cells and recomputed rates. |

A text witness uses `file`, `locator`, and `quote`, or `span_id` with optional subclause `quote`. Supply both `start` and `end` for an exact occurrence in a block or provide contextual `prefix` and `suffix`. Offsets count Python Unicode characters and are zero-based and half-open. A visual witness uses `file`, `locator`, `region` as four coordinates from 0 to 1 with top-left origin, `observed`, `method`, `precision`, and optional `panel`.

When a `quote` is absent, provide a `span_id`, an exact block location, or a block location with `start` and `end`. A uniquely sufficient contiguous selection uses up to three sentences and records its rationale. CSV/TSV cell evidence can attach the same-column header and row label. Read the returned candidates when the correct window remains ambiguous.

`quantity_checks` records the original and claim expressions, their evidence ID, conversion and supporting header where applicable. Material reviews hold the result short of success. Resolve a review by narrowing the citation or by adding `review_confirmations` to the affected draft. Each entry has the `risk` from quality.json, the complete set of cited `evidence_ids`, and a nonempty `note` explaining what was checked in the original. Definite contradictions remain errors. An unresolved claim has `validation_status: requires_review` and cannot support an affirmative linked answer.

A table witness may use `{"file":"paper.pdf","table":"table:i","row":"<row ID from read>","column":2,"role":"support"}`. The compiler resolves this selection to a source cell, then links applicable labels, headers and notes. To audit OCR corrections, cite the unmodified OCR transcription and an overlapping visual witness with the actual reading. Optional `ocr_correction` records the OCR `locator`, the visually `observed` text and `reason`. Original and corrected readings are kept as separate records.

Use `state.json` → `verdicts` to store `given_claim`, `verdict`, `reason`, `limits` where appropriate, and `claim_ids`. When no claim supports the decision, supply actually inspected `searched` locations. Canonical outcomes include `supported`, `partially_supported`, `insufficient_evidence`, `contradicted`, `not_found` and `undetermined`. The contract can use its own term through `verdict` with a corresponding canonical `verdict_type`.

`C-` IDs encode case, proposition, qualifiers and source versions. `E-` IDs encode original version and anchor. Keep claim-specific evidence roles in the claim. A custom result may use `claim_ids` and `evidence_ids`, with the matching claim and original anchors `id`-identified in the same JSON. If a new contract uses other names or structures, use an explicit candidate and review all scientific fields against the ledger before delivery.

## Work state

Use `sources` rows keyed by `file`. Authors are an array or null. Provide title, year, version, identifier and source type when the source establishes them, using `anchors` keyed by metadata field for precise verification. Set missing metadata to null and explain why. Inspect metadata candidates before promoting them. Use `scope` entries such as `{"file":"S1","section":"Results"}`, with `skips` mapping span IDs to reason strings. Use `uncertainty` to record unresolved evidence, `changes` for actual edits, and `status` for `success`, `partial`, `undetermined`, `failed`, or `refused`. The contract may use a different status vocabulary, so map it explicitly and verify the resulting meaning.
