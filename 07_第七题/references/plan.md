# Decision and plan interfaces

Use case-relative paths and the actual card and unit IDs from prepare. A single cite group uses an array of links. Several placeholders use an array of link arrays, in placeholder order. Create one unit decision for each clause. Record author-directed positioning as `identity-only`. Acknowledge the limitation when an indirect or partial source requires qualified wording.

```json
{
  "bindings": {"article.pdf": "lib1/study"},
  "field_decisions": [
    {
      "record": "lib1/study",
      "field": "volume",
      "before": "2",
      "after": "7",
      "select": {"card": "actual-header-card", "quote": "Volume 7"},
      "corroborate": [],
      "reason": "The formally published masthead identifies the volume"
    }
  ],
  "old_labels": {"main": {"8": "lib1/study"}},
  "placements": [],
  "noncitations": [],
  "items": [
    {
      "unit": "actual-unit-id",
      "action": "cite",
      "new": "At week 8 the covered dock recovered 47%{{cite}}.",
      "reason": "Correct the value for the specified arm",
      "links": [{
        "record": "lib1/study",
        "basis": "direct",
        "why": "Matches site, protocol, visit and measurement",
        "evidence": [{
          "card": "actual-structured-card",
          "field": "recovery",
          "where": {"site": "Dock", "protocol": "covered", "visit": "week 8"}
        }]
      }]
    }
  ]
}
```

Placeholders follow the supported fact. Preserve punctuation and add a preceding space in the template when the target convention requires one. For `keep`, explain why the unit fits, such as an author-defined method or a transition. For `uncertain` or `contradicted`, explain the gap and use `new` for any authorized revision. A partial unit edit can give `old` and `unit_location`. The remainder is flagged for review. Use `placements` with `quote`, `records`, `location` and `reason` for author-specified placements. Supply `links` to record substantive support.

A location can use `prefix`, `suffix`, `occurrence` numbered from 1, or an audited `start` offset. `noncitations` uses `quote`, `location` and `reason`. Anchors must resolve uniquely. An existing citation may be explicitly removed with `remove_citation`. Original note definitions and protected blocks require inspection before editing.

## Low-level plan

For author-directed Pandoc or LaTeX insertion, `markers.py --case CASE --draft draft.md --placements placements.json --style pandoc --out OUTPUT` accepts the `placements` array as a standalone JSON file. The same placement can be rerun against the revised draft without adding a duplicate citation.

Run `sync.py run --case PATH --plan reviewed-plan.json --out OUTPUT` when the exact edits are known. This shares the finish renderer. The plan accepts `draft`, `mode`, `style`, `libraries`, `sources`, `bindings`, `edits`, and the decision fields above except `items`. A library requires `file` and may specify `ns`, `format` and `encoding`. Sources can be a list of paths with separate bindings, or a map from record to path. Each edit contains `old`, `new`, `location`, `reason` and optional `scope`, `links` and `locator`. Use `style: {"csl":"styles/custom.csl"}` for a case-provided style.

Set `bibliography.include` to `all` if required. For independent tables, supply `bibliographies` keyed by scope. Each has a unique `old` anchor and `body_extent` as an exact selector or a non-overlapping pair of character offsets. `heading` controls the output heading. Keep TeX and JATS on a shared list unless the case supplies a manual native write-back plan.

## Result contract

`contract_map` maps a target field or dotted path to an observed fact such as `artifacts.revised`, `main_result`, `uncertainty`, `sources` or `changes`. Paths beginning with `/` use JSON Pointer. Use `contract_values` only for true case-specific values that the script cannot infer. `status_map` adapts status enum labels. `attachments` requires a relative `file`, unique `role`, and specific `reason`. Strict schemas keep the original `case_id` and allowed fields. Risky or unsupported contracts should be reviewed independently rather than filled with dummy values.
