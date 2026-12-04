# Workflow and budget

|User intent|Task mode|Required for final validation|
|---|---|---|
|Produce both sections|full|Brief, ledger, matrix, gap challenge, outline and contribution mapping|
|Write the introduction|introduction|Brief, ledger, comparison of closest work, gap challenge, introduction outline and contribution|
|Write related work|related|Research question, ledger, comparison matrix and thematic outline|
|Establish research positioning|position|Brief, ledger, comparison, challenge, bounded contribution and positioning memo|
|Edit a passage|edit|Exact authorized range and only the relevant brief and evidence|
|Insert or verify references|citations|Target clauses, original evidence and bibliography identity; preserve wording if only citations are requested|
|Review a draft|review|Original draft and evidence; three tracks. The editable review is the primary deliverable if requested|

Three operating levels are full, section/positioning, and bounded. If multiple intents are requested use the broadest one that covers the actual deliverable. Only use a narrower route when the case asks for it. The inspection command exposes explicit task_mode when supplied. Otherwise read the natural-language case and record a short reason in task_basis. Never infer the mode from a domain label.

Author each work JSON under the key's filename in the templates. Papers have distinct version IDs P and a shared work identity W. The brief, matrix, gap, outline and manuscript share question and evidence IDs. Store unknown information as empty/nullable fields where permitted and explain meaningful gaps in revision_log.

### Early partial draft

For full, introduction, related and positioning routes, publish a checkpoint once the draft contains useful evidence-grounded prose. Write `task_spec`, `research_brief`, `evidence_ledger`, `revision_log`, `delivery` and `marked.md`. List the actual unfinished section or missing source in `revision_log.uncertainties`. Bind the partial manuscript to the original contract and set `delivery.status` to `partial`. Publish with:

```sh
python3 /skills/weekly-skill/scripts/rae.py checkpoint
```

The checkpoint checks the sources, marked claims, case contract, maximum length, existing edit constraints and declared artifacts. The internal full-draft minimum, missing headings, argument records and reviews can wait. If the case contract already requires those items for a partial result, keep the draft in work until it satisfies the contract. If a gap is still under challenge, leave it unresolved or omit it from the checkpoint. Continue in the work folder. The final build validates the normal route and can replace the checkpoint. A repeated checkpoint preserves the existing output. On short tasks that can finish in one pass, proceed directly to final review.

For text use the original file, section and line range. For JSON use a pointer to the exact node. For PDFs use `index paper.pdf --extract prior.txt --term "evaluation"` when pdftotext is available. Otherwise use a native reader/OCR and save UTF-8 page text in work with form-feed characters between pages. Preserve original page numbers, including empty or unreadable pages. Reuse the extract with `index paper.pdf --from-extract prior.txt --page 4 --limit 20`. Use `next_after_line` as `--after-line` to continue. Keep the source PDF, extract filename and original page in the evidence record. Inspect the visible page for dual columns, row/column alignment, units or OCR-sensitive signs. Search supplied material first for versions, alternative terms and appendices. When the task authorizes more literature, distinguish bibliographic leads from verified originals.

The official limit is 64 requests, 900 seconds and 16,384 tokens per response including reasoning. Typical short runs can group phases and use roughly 2–4 calls for routing and sources, 2–5 for comparison/position and composition, 3 separate review passes, 1–3 for revision and delivery. These are planning ranges. Use the actual harness telemetry where available. For long inputs prioritize the target paper's methods and results, the closest work and consequential contradictions, then check remaining coverage. Save a real partial deliverable while time remains. Do not search indefinitely for proof of novelty.
