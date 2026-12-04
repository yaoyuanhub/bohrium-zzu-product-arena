# Workflow and budget

## Select a route and retain one working manuscript

|User intent|Task mode|Required work before drafting|
|---|---|---|
|Produce both sections|full|Brief, ledger, matrix, gap challenge, outline and contribution mapping|
|Write the introduction|introduction|Brief, ledger, comparison of closest work, gap challenge, introduction outline and contribution|
|Write related work|related|Research question, ledger, comparison matrix and thematic outline|
|Establish research positioning|position|Brief, ledger, comparison, challenge, bounded contribution and positioning memo|
|Edit a passage|edit|Exact authorized range and only the relevant brief and evidence|
|Insert or verify references|citations|Target clauses, original evidence and bibliography identity; preserve wording if only citations are requested|
|Review a draft|review|Original draft and evidence; three tracks. The editable review is the primary deliverable if requested|

Three operating levels are full, section/positioning, and bounded. If multiple intents are requested use the broadest one that covers the actual deliverable. Only use a narrower route when the case asks for it. The inspection command exposes explicit task_mode when supplied. Otherwise read the natural-language case and record a short reason in task_basis. Never infer the mode from a domain label.

## Full, section and positioning routes

1. Read the target's method, results and limits before choosing the prior-work comparison. Start with the closest prior on the same question and at least one useful contrast or counterexample when one exists. For each source, read the passage that can answer your question. Keep the full search coverage required by the task. For loose leads, missing source versions or noncomparable outcomes, document the boundary and proceed with supported observations.
2. Record evidence and place each gap or contribution at the level the sources support. Decide what a reader should learn in each requested section, using the existing outline and comparison records. One comparison may fill a paragraph or a clause. The subject and task determine the structure. The outline is an internal working view.
3. Run `python3 /skills/weekly-skill/scripts/rae.py compose` once to validate the argument and retrieve a drafting brief. Use `--section introduction`, `--section related`, or `--section position` to limit a long view when the outline contains that section. Start with `target_readback` for method, data, result and scope evidence. Extract the scientific meaning from those source passages. Where the source distinguishes collected and analyzed material, carry both into the first draft. Use the central comparison axis for each selected group and open the full matrix when another axis matters. Read originals if the excerpt is truncated or extracted.
4. Write one clean, readable manuscript and retain claim marks in the working copy. Preserve the section contract, the author's intended stance and claims already supported by the evidence. A source can motivate the question briefly in the introduction and receive a substantive comparison in related work. If both sections make the same point, keep it in the place that answers the reader's question and use the space to explain the next step. Use the provisional publication path only when the finished draft may not be ready in time.
5. Run `rae.py check --phase manuscript --readback` to validate the text and get the evidence locations for the highest-impact review sentences. Save the checked first manuscript. This stage requires the manuscript and scientific argument. Prepare the revision log and delivery bindings after reading. A new counterexample sends its affected gap, contribution and paragraphs back through existing records. Wording corrections stay in manuscript and review. Use the original delivery contract during build. The `check --phase draft` command can also check a prepared delivery contract before final review.

## Bounded edits, citations and review

Keep a usable original and locate the editable span. Read the neighboring paragraph and the specific original sources relevant to this request. Check scope and evidence, then make the requested correction or return the requested review. A citation-only request preserves the supported sentence around the citation unless the user authorizes a factual correction. If the original claim exceeds the source, explain the issue in the permitted output and offer bounded wording. Skip `compose` for these routes.

Author each work JSON under the key's filename in the templates. Suffix new IDs consistently across all records for the case. Papers have distinct version IDs P and a shared work identity W. The brief, matrix, gap, outline and manuscript share question and evidence IDs. Store unknown information as empty/nullable fields where permitted and explain a meaningful gap in revision_log. Set task_spec.status to partial only when the early argument cannot be completed from available materials and then use an appropriate final delivery status. Whole missing intermediate files remain errors on the full route.

For supplied text locate an excerpt by original file, actual section and line range when available. For JSON use a pointer to the exact node. For PDFs use `index paper.pdf --extract prior.txt --term "evaluation"` when pdftotext is available. Record the source PDF and then the extract file with page and optional page-local lines. For a scan or complex table use the visible original page to check row/column and signed units. An extract or an OCR match still needs source review. Search supplied material first for differently named versions, alternative terms and appendices. If a task explicitly authorizes additional literature, separate bibliographic leads from verified originals and document the origin and workspace availability. Routine evaluation uses the provided original files.

The official limit is 64 requests, 900 seconds and 16,384 tokens per response including reasoning. Decide how to deliver while there is time to build and inspect the output. Batch original-file reads where possible. Reuse the verified evidence in drafting and review. Reserve time for the required final formats and artifact inspection. Finish once the requested coverage, scientific support and delivery pass.

### Publish a supported partial draft if needed

Use the normal draft files and `rae.py build --partial` when a material gap or the remaining budget threatens the final delivery. Prepare only supported material that can be edited or used now. Set `delivery.status` to partial and encode it according to the case's result vocabulary. In `revision_log.uncertainties` identify the actual omitted comparisons, unchecked sources or undelivered artifacts and their effect. Use the original contract, scope and required filenames. For a partial case with insufficient literature, represent that honestly in the comparison and argument records.

The command uses the normal draft checks, including the original contract, marked claims, layout requirements and declared artifacts. Full review is required for a regular build. The partial command only writes to an unused destination. Continue reviewing and editing in work, then use the regular build to replace that draft with the reviewed result. When a usable draft satisfies the task and there is time to review it immediately, complete the review and publish once.
