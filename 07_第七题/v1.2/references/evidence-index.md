# Evidence and replay

Use the prepared work directory only for the original inputs and reviewed decisions. Read the actual page, record or table before assigning a direct citation. A scholarly claim and a search hit can refer to the same paper and still describe different experimental conditions.

```sh
python -B scripts/example.py --dir ./accepted
python -B scripts/example.py --dir ./wrong-group --reject
python -B scripts/sync.py trace --case ./accepted/input/case.json --out ./accepted/output --citation 0
python -B scripts/sync.py trace --case ./accepted/input/case.json --out ./accepted/output --record lib1/study
```

The first example applies a volume correction and uses the selected covered-group observation. The second retains the manuscript sentence and reports a rejected direct citation. Its independently verified volume correction is still applied. Each run creates its own input and work directories.

## Observation selection

Use `paperflow.py search --query "week 8 recovery" --observations` with the same case and work arguments used for prepare. The returned `obs_id` points to a measured value in a selected source range. For structured evidence use `--source results.csv --field recovery --where '{"group":"A","visit":"week 8"}' --observations`. If more than one row matches, narrow the conditions or specify the exact card and verify the original row. Table evidence still uses an exact cell selector. Source records bind their own values, header labels, units and conditions.

```json
{
  "record": "lib1/A",
  "basis": "direct",
  "why": "The eighth-week treatment observation reports the value",
  "claim": {
    "requires": {"arm": "treatment", "visit": "week 8", "metric": "recovery", "value": "7", "unit": "percent"}
  },
  "evidence": [{
    "card": "actual-prepared-card",
    "quote": "7%",
    "prefix": "第 8 周为 ",
    "condition_anchors": {
      "arm": {"quote": "治疗组"},
      "visit": {"quote": "第 8 周"}
    }
  }]
}
```

The record, card, quote and context must be replaced with actual input data. When text repeats, select occurrence or exact surrounding text. A quote like `7%` can be a substring of `17%`, so keep a distinguishing prefix. Selectors are checked against the parsed observation. An unrelated source clause cannot supply a missing arm or time. Where a case confirms domain aliases, set `observation_aliases` in `case.json` using role → literal alias → standardized value. For example, `{"arm":{"North Bay":"northbay"}}`. The parser records raw wording and position alongside normalized values.

For repeated values in one clause, the parser requires an evident before-value or after-value position pattern. It also supports aligned `respectively` and `分别` lists with a matching count and ordered conditions. Statistical roles distinguish a confidence level, an interval bound, and a point estimate. Interpret the science and inferential claims by reading the source. If the text does not establish a unique relationship, keep the affected claim unresolved and refine the selection.

## Field audit and manuscript metadata

`field_decisions` change the structured record before the selected bibliography style is rendered. To correct an explicit volume statement in the draft, also add a `field_claims` array to its edit. For example, `{"record":"lib1/A","field":"volume","before_quote":"Volume 2","after_quote":"Volume 7"}`. The text before and after must match the reviewed field decision at those exact spans.

The legacy `field-evidence.json` retains effective field decisions. `evidence-index.json` additionally includes `effective_fields` for carried, normalized, inherited, changed or missing values and `field_history` for applied and refused attempts. Original witnesses preserve native roles, raw values and source pointers. Treat identical or republished records as the same origin unless independent authority is established from the originals.

## From the edited file back to the original

- `citations` links the manuscript range and visible mark to original publication keys, a rendered bibliography entry, and accepted observation IDs.
- `bibliography` records actual positions in `references.md` and the reverse set of citation IDs in that scope.
- `observations` records source identity, location, decoded value, raw unit and condition anchors. Scans preserve crop fingerprints and human transcription status.
- `sources` records input or receipt paths, source fingerprints, intended editions, and local snapshot locations. `records` preserves original library IDs, normalized identifiers and canonical links.

`verify` opens the actual artifacts and replays edits, bibliography decisions, original field parsing and observations from the snapshot. A rehashed edited library or evidence index still fails if its data disagree with the original. An old decision set is rejected when its prepared originals change. Use a new working directory or re-prepare before editing.

If a specified CSL processor is unavailable, the available input and machine library are retained with a partial status. Use `inspect` to list candidate drafts, then prepare an explicit draft selection. When writing from sources with no existing draft, create the draft alongside a case copy in work, preserve the original case ID and contract, and run the same review workflow. Catalog-only inputs use `prepare --mode catalog`, then `finish` and `verify`; they still apply edition and field decisions.

Position conventions follow [W3C text selectors](https://www.w3.org/TR/annotation-model/#selectors) and [JSON Pointer](https://www.rfc-editor.org/rfc/rfc6901). Publication roles and style behavior use [Crossref's bibliographic guidance](https://www.crossref.org/documentation/principles-practices/best-practices/bibliographic/) and the [CSL specification](https://docs.citationstyles.org/en/stable/specification.html).
