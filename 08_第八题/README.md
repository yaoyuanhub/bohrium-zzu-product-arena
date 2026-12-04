# Research Argument Engine 5.3

Install the contents of this directory at /skills/weekly-skill in the Bohrium Harness. When using a different Agent, point it to the installed SKILL.md and substitute local paths in the following commands. Python 3.8+ is needed for the deterministic helpers. The [workflow](references/workflow.md) describes the optional native PDF extraction and Agent responsibilities. No network package downloads or model credentials are required by the Skill.

```sh
python3 /skills/weekly-skill/scripts/rae.py inspect
python3 /skills/weekly-skill/scripts/rae.py index material.md --term hypothesis --term appendix
python3 /skills/weekly-skill/scripts/rae.py check --phase evidence
python3 /skills/weekly-skill/scripts/rae.py compose
python3 /skills/weekly-skill/scripts/rae.py check --phase manuscript --readback
python3 /skills/weekly-skill/scripts/rae.py review-packet scientific
python3 /skills/weekly-skill/scripts/rae.py build
```

For a specific claim, append `--claim C5` to review-packet. Where a long or incomplete case needs an intermediate delivery, see the partial build in the [workflow](references/workflow.md).
The compose command uses the same argument validation and emits a section-selectable writing brief. It does not create additional working records. For a scoped edit, citation insert or review, use the bounded route from the workflow.

All commands accept local `--input`, `--case` and `--work` overrides. Build also accepts `--out`. It writes the editable manuscript, case-specific result.json, evidence_ledger.json, review_report.json and revision_log.json. Where the workflow used a comparison matrix, gap analysis or argument map, the builder also exports those checked records for review. `--name` changes the manuscript extension to md, tex or txt. For required DOCX or other artifacts, use the available authoring and rendering tools and inspect the actual file. Put the filenames in delivery.artifacts and use the original contract's names and fields. See the [data reference](references/data.md) for bindings and constraints.

Run the [offline example](examples/walkthrough.md) after installation or edits. Errors produce a structured report and preserve earlier valid output. Inspect manual_checks even if the command succeeds. The schemas cover common contract keywords and declared internal records. For an unsupported case contract rule, verify it against the original case yourself. Scientific support and honest review attribution require independent judgment.
