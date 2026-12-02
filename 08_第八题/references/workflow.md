# Workflow and budget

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

Author each work JSON under the key's filename in the templates. Suffix new IDs consistently across all records for the case. Papers have distinct version IDs P and a shared work identity W. The brief, matrix, gap, outline and manuscript share question and evidence IDs. Store unknown information as empty/nullable fields where permitted and explain a meaningful gap in revision_log. Set task_spec.status to partial only when the early argument cannot be completed from available materials and then use an appropriate final delivery status. Whole missing intermediate files remain errors on the full route.

For supplied text locate an excerpt by original file, actual section and line range when available. For JSON use a pointer to the exact node. For PDFs use `index paper.pdf --extract prior.txt --term "evaluation"` when pdftotext is available. Record the source PDF and then the extract file with page and optional page-local lines. For a scan or complex table use the visible original page to check row/column and signed units. An extract or an OCR match still needs source review. Search supplied material first for differently named versions, alternative terms and appendices. If a task explicitly authorizes additional literature, separate bibliographic leads from verified originals and document the origin and workspace availability. Routine evaluation uses the provided original files.

The official limit is 64 requests, 900 seconds and 16,384 tokens per response including reasoning. Typical short runs can group phases and use roughly 2–4 calls for routing and sources, 2–5 for comparison/position and composition, 3 separate review passes, 1–3 for revision and delivery. These are planning ranges. Use the actual harness telemetry where available. For long inputs prioritize the target paper's methods and results, the closest work and consequential contradictions, then check remaining coverage. Save a real partial deliverable while time remains. Do not search indefinitely for proof of novelty.
