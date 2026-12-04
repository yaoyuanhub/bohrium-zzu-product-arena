# Independent review and revision protocol

Use `rae.py review-packet scientific`, `argument` or `writing` for the clean draft, case and original-file pointers. Give an isolated reviewer that packet, this protocol and the selected original input. Hold back author reasoning, other reviewers' opinions and proposed fixes during the first read. Separate readers are preferred if the harness provides them. Where the harness has a single author, perform three focused readings separately before revisions, identify them as separate_pass and state the shared-context limitation. If a track cannot be performed, use unavailable with the cause. Never invent reviewer names, independent execution or findings.

|Track|What to do|Examples of evidence to cite|
|---|---|---|
|scientific|From source answer what was measured, whose claim it was, under what comparator, unit or assumptions, what values and what bounds. Then compare each consequential claim with those answers.|Original page, table with row and column, theorem assumption, alternative source or original bibliography entry|
|argument|Infer the paper's problem and contribution from the text. Try the closest work as a counterexample to the gap. Check that each section serves a distinct role and that the stated contribution solves the same problem.|Comparative source excerpt, counterexample, exact gap sentence, target method and result|
|writing|Read continuously before looking at evidence notes. Identify repetition, ambiguity, non sequiturs, inflated phrasing, uneven register and local edits that break neighboring sentences. Check retained scientific detail.|Sentence or section pair, neighboring locked passage, one short suggested replacement|

### Scientific readback

For each consequential quantitative sentence, read the source location from the packet before judging the claim. Match the population or dataset, denominator or independent unit, measurement and aggregation, comparator and direction, units and conditions. A packet's declared metric and scope help find the passage. The original decides what they mean. Verify the labels against the original header, footnote or methods when a table provides the value.

For example, if 8 of 17 tested models met a criterion across all tasks, retain the denominator of 17 tested models and the cross-task criterion. An eligibility clause that appears to narrow the denominator or a statement about doing well on any one task changes the result. For a correction preserve the governing subject and condition in the revised sentence. Where a value needs a deterministic check, fill `claim.values` with the paired original and draft phrases. Use the group labels in those phrases if the number could attach to a different group. The check locates those phrases. Read them for units, aggregation, and scope.

### Argument readback

Read the clean text from the introduction's last paragraph into the relevant related-work paragraphs. Find the exact lines that establish the shared problem, compare the approaches on a common dimension, and explain what the distinction changes for this study. A paragraph that reports two study summaries and then jumps to the target study needs a bridge if the comparison matters to the argument. For example, an individual-level observation and an institutional analysis can motivate a question about how the institution shapes individual participation. Say what each actually studied and give the scientific reason to connect them. A brief source-limited review can acknowledge that evidence supports only one route.

Use actual manuscript lines and evidence IDs for findings. A structural pass or a populated comparison matrix leaves this reading necessary. Check that the introduction motivates the question while the related work supplies the comparison or boundary that extends it.

Return specific locations, evidence pointers, severity, problem, consequence and suggested change. Critical means a conclusion or case requirement becomes invalid. Major means a material defect in argument or clarity. Minor means a local wording issue. Use issue IDs, map evidence IDs in the consolidated report, and mark must_fix when authors should resolve it before delivery. Explain what was checked in limits even when the reader finds no actionable issue. Keep addressed issues with change IDs. After revision reread affected claims and neighbors. The final report stores the new draft SHA-256. A successful validation means the records and draft are consistent, and the review findings retain their stated basis.
