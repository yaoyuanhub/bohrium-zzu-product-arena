---
name: citation-sync
description: "Update citation placement, numbering, bibliography metadata and source evidence in editable scholarly manuscripts. Use for reference deduplication, reference-format conversion, DOI checks, and claim-to-source review."
---

# Citation sync

Read `/input/task.md`, `/input/case.json`, and the actual inputs. Identify the target editable artifact, formatting and source constraints, and exact `output_contract`. Deliver the editable artifact and its synchronized bibliography under `/app/output`. Include the original `case_id` and all required fields in `result.json`.

## Run the workflow

Use the scripts next to this Skill. The installed default uses the following locations.

```sh
S=/skills/weekly-skill/scripts
W=/app/work/citation
C=/input/case.json
O=/app/output
python -B "$S/sync.py" inspect --case "$C" --work "$W"
python -B "$S/paperflow.py" prepare --case "$C" --work "$W"
```

- Choose the manuscript from the task if there are multiple candidates. Rerun prepare with `--draft relative/path`. For a new manuscript, first write an editable draft in the case workspace from the original materials. Use a working case copy that carries the exact original `case_id` and contract, with its materials and draft available beside it. For a reference-only deliverable use `--mode catalog`.
- If time is short and an actual editable draft exists, `sync.py checkpoint --case "$C" --draft relative/path --out "$O"` saves an early copy. The final run replaces the checkpoint on successful publication.
- Open `review.md` for the first decisions, `session.json` for the complete unit list, `fields-index.json` for original metadata, and `field-review.json` for possible corrections. Use search before opening long extracted pages. Inspect the original page or experimental row before accepting numerical matches.
- Write decisions to `decisions.json`. Keep evidence location close to each clause. Cite individual papers within a group only for the contribution they actually support. Retain editor/author roles and publication versions. If two statements share a number, use conditions, units, results, and the original row or table cell to resolve the distinction.
- Map required contract fields from actual artifacts or verified facts. Confirm whether attachments and real previews are required. For source restrictions keep the default offline behavior.

```sh
python -B "$S/paperflow.py" search --case "$C" --work "$W" --query "group outcome week 8"
python -B "$S/paperflow.py" search --case "$C" --work "$W" --source results.csv --field recovery --where '{"site":"Dock","visit":"week 8"}'
python -B "$S/paperflow.py" finish --case "$C" --work "$W" --out "$O"
python -B "$S/sync.py" verify --case "$C" --out "$O"
```

Open the editable output and `references.md`. Check `author-review.md`, the ledger, and the submitted `result.json` against the actual task. The program replays field provenance and citation decisions from original inputs. The agent still judges whether a selected passage supports the scientific wording and whether the manuscript meets its intended audience and format. When some sources are missing, retain the usable portion and describe the exact open issue.

## Read when needed

- [Workspace, artifacts and recovery](references/workspace.md)
- [Decision and low-level plan interfaces](references/plan.md)
- [Field, source and numerical evidence](references/field-workflow.md)
- [Input formats, styles and dependencies](references/formats.md)
- [Identity, numbering and verification](references/methods.md)
