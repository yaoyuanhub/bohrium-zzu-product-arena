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

Original marker IDs are in `session.json.original_markers`. A complete edit touching a single old marker and supplying one new citation group implicitly targets that marker. For several markers, add `marker_actions` to the edit or unit decision. For example, `{"marker":"main:42-46","action":"replace","placeholder":1}` names the original marker and its 1-based target. For a removal use `"action":"remove"` and a specific `reason`, or set `remove_citation: true` on a reasoned edit. Partial coverage and unresolved competing edits remain in review.

Use `relations` to keep distinct editions apart and `merges` to explicitly identify same-edition records. Both are arrays of `{"keep": "lib1/A", "other": "lib1/B", "reason": "...", "proof": ...}`. Relations also accept a `kind` such as `preprint-final`, `conference-journal`, `supplement`, `correction-of`, `different-version` or `distinct`. Proof can be a card with exact quote, a case-relative original file with optional physical page and exact quote, or a raw `source_key` and `field`. An array of witnesses may establish the relationship together. Read the original witness, identify both publication records, and record the same-edition or distinct-edition statement before applying the decision.

For author-directed Pandoc or LaTeX insertion, `markers.py --case CASE --draft draft.md --placements placements.json --style pandoc --out OUTPUT` accepts the `placements` array as a standalone JSON file. The same placement can be rerun against the revised draft without adding a duplicate citation.

Run `sync.py run --case PATH --plan reviewed-plan.json --out OUTPUT` when the exact edits are known. This shares the finish renderer. The plan accepts `draft`, `mode`, `style`, `libraries`, `sources`, `bindings`, `edits`, and the decision fields above except `items`. A library requires `file` and may specify `ns`, `format` and `encoding`. Sources can be a list of paths with separate bindings, or a map from record to path. Each edit contains `old`, `new`, `location`, `reason` and optional `scope`, `links` and `locator`. Use `style: {"csl":"styles/custom.csl"}` for a case-provided style.

Set `bibliography.include` to `all` if required. For independent tables, supply `bibliographies` keyed by scope. Each has a unique `old` anchor and `body_extent` as an exact selector or a non-overlapping pair of character offsets. `heading` controls the output heading. The TeX adapter detects self-contained BibLaTeX `refsection` environments as separate scopes. A nested `refsegment` shares its containing scope. For an existing managed bibliography resource, use `"tex_bibliography":{"replace":"old.bib"}` in the case or low-level plan. JATS supports a single list.

## Result contract

`contract_map` maps a target field or dotted path to an observed fact such as `artifacts.revised`, `main_result`, `uncertainty`, `sources` or `changes`. Paths beginning with `/` use JSON Pointer. Use `contract_values` only for true case-specific values that the script cannot infer. `status_map` adapts status enum labels. `attachments` requires a relative `file`, unique `role`, and specific `reason`. Strict schemas keep the original `case_id` and allowed fields. Risky or unsupported contracts should be reviewed independently rather than filled with dummy values.
