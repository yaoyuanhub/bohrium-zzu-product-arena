# Field and claim review

Read the masthead, applicable DOI, and actual page or record. Specify a typed original field as `lib1/key#volume`, a card with a complete labelled excerpt, or a supported registry receipt with `{"registry":"registered/path.json"}`. Every selected witness and corroborating witness must express the requested field and value. When a volume says 73, a shorter substring reading 7 cannot substantiate the correction. When a result is disputed keep the current metadata until a source establishes the right value. Treat an article identifier, issue and page as distinct. Count author order and keep editors in their original role.

Check DOI registration only when the case permits outside metadata. `prepare --check-doi --doi-limit 8` queries Crossref over HTTPS with limits. `--registry` takes a case-relative Crossref export or receipt. Compare DOI, title and publication type before treating it as corroboration. Registry metadata does not determine whether a result supports the prose.

For direct scientific support, quote a specific result with its measurement. Pick `must_contain` and `same_clause` terms when needed. A card can use `quote` plus `prefix`, `suffix` or `occurrence`. The program checks the original enclosing clause before accepting the number, unit, and qualifiers. A separate `context_evidence` list and `context_reason` on a link can document a reference to an adjacent earlier subject in the same original. Read the selected clause and the context before making that decision.

A structured selector uses `field` and `where`. For multiple hits, inspect the matching original record and use its explicit card ID. A PDF table selector uses `cell: {"row":"covered","column":"Week 8 (%)","unit":"%"}` with a unique first-column and first-row label, or 1-based physical grid indices. A bare value needs a unit in its field, header, or applicable table note. Validate repeated headers and continuation pages in the PDF.

If a citation group follows multiple clauses, attach it immediately after its supported statement, or provide `claim` in the link with an exact `quote` (and optional `location`). Add explicit `conditions` such as `{"arm":"A","visit":"week 8","metric":"recovery"}` when the labels need to be stated. A structured witness can record these through the chosen row's fields. Inspect the final span and measurement witnesses in the ledger.

For a manually identified grid, use `paperflow.py table --case CASE --work WORK --source paper.pdf --page 3 --x 60 180 300 --y 120 150 180 --caption "Table 1"`. The x and y values are physical boundaries in points. Use `--header-rows` for adjacent header levels and `--note-box X0 Y0 X1 Y1` to include a table note. Recheck split tables page by page.

If the text layer is absent or misleading, open and read the PDF crop. Record the literal transcription with `paperflow.py transcribe --case CASE --work WORK --source paper.pdf --page 3 --box X0 Y0 X1 Y1 --quote "text"`. Pick the generated transcript card by ID. The program checks the page, rectangle and image octets. The agent is responsible for the reading. For layouts a table detector cannot recover, use a tightly cropped cell with its row and column documented in the decision.

For changes expressed as percentage points or relative percentages, bind the exact selected values:

```json
{
  "kind": "percentage-points",
  "operands": [{"proof": 0, "value": "42"}, {"proof": 1, "value": "47"}],
  "places": 0,
  "claim_text": "increased by 5 percentage points"
}
```

Add the calculation to the relevant link under `calculations`. Proof indices are zero-based within that link. An optional zero-based `measurement` picks a single observation from a proof with multiple values. Operands are baseline then follow-up. Make sure both use the same population, outcome and measurement scale. A defensible relative-percent claim identifies its relative change, while a difference of rates uses percentage points. The ledger records operand locations, formula, formula denominator, unrounded and rounded results.
