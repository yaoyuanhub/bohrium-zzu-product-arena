---
name: nanopub-evidence
description: Read research papers and tables to answer questions, extract atomic scientific claims or verify supplied claims with replayable evidence and the required JSON or Nanopublication RDF outputs.
---

# Nanopublication evidence

Open the case's `task.md` and `case.json` first. Identify each question or verification item, the required extraction scope, and the exact output fields. Run these commands from this skill's directory.

```sh
python -B scripts/study.py load --input /input --work /app/work --out /app/output
python -B scripts/study.py read --work /app/work --span S1.3,S1.4
python -B scripts/study.py build --work /app/work --fields /app/work/answers.json
```

Use IDs from the current load preview. If its complete quotes establish the answer and conditions, save your draft and go straight to build. Otherwise read the named sections, page, table cells and relevant methods or notes together. `read` returns exact text and the next part. Start writing findings while reading.

For a PDF table, inspect the outline and read `--table table:i` or its printed-number alias, then select a returned row and column. For a visual object, read `--figure figure:4` or `--object equation:1`; render the supplied region if the claim depends on the image. When the selected witness is from OCR, read the original rendered region before accepting a numerical claim and record a visual context witness. Store verification outcomes in `state.json` under `verdicts` as described in the fields guide.

Save an array in `/app/work/batches/01.json`. Each claim has `local_id`, `subject`, `relation`, `object`, `statement`, `qualifiers`, `interpretation`, `basis`, `confidence`, and `evidence`. Supply a `span_id` or `file` and `locator` to let build select an evidence window. Add a precise `quote` when the region contains multiple groups, endpoints or readings. Attach context for methods, labels and footnotes, and counterevidence for opposing observations made under comparable conditions. Use `"claim_ids":["@local-id"]` in the requested answers. See [the field dictionary](references/fields.md).

- **Answer questions.** Respond to every subquestion in its requested language. For each decisive claim, bind the original value, group, condition and endpoint. Attach the original unit and denominator when they matter.
- **Extract a specified range.** Add the file and section or locator to `state.json` → `scope`. Bind each in-scope span or explain its exclusion under `skips`; skim candidate ranks only to prioritize reading.
- **Verify supplied claims.** Preserve the original claim, verdict and reason in the requested result fields. Use the evidence to distinguish supported, supported only in a specified scope, contradicted, and unresolved. A contradiction needs the same comparison, metric, conditions and time. Keep local corrections tied to the precise affected result.
- **Split independent propositions.** Read each statement with only its linked evidence visible. Verify the subject and comparator, direction, scope, uncertainty and attribution. Preserve a hypothesis as a hypothesis, a nonsignificant test as a nonsignificant test and a source's unreported endpoint as a gap.

Use `state.json` for uncertainty, source metadata and actual edits. Build a partial result after the first grounded batch. Inspect `quality.json` for `CHECK` errors, material `REVIEW` risks, evidence fixes and `UNCOVERED` scope. Re-read the identified original, correct the draft or record an evidence-bound confirmation when human review is needed. Complete the requested fields and files before setting success. For PDF layout use a physical page or block, and follow the figure and table entries from the load outline.

When needed, see [workflow](references/workflow.md) for evidence and numerical decisions, [operations](references/operations.md) for tables, PDF rendering, exports and replay, and [the teaching example](examples/README.md) for a complete small run.
