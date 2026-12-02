# Fictional worked example

The sample optical pulse study demonstrates authoring and validation. The independent review tracks are marked unavailable because this is a deterministic fixture. Use the current case materials when authoring real work.

~~~sh
python3 scripts/rae.py inspect --input examples/input
python3 scripts/rae.py index target.md --input examples/input --term "median" --context 0
python3 scripts/rae.py check --input examples/input --work examples/work --phase argument
python3 scripts/rae.py review-packet scientific --input examples/input --work examples/work
python3 scripts/rae.py build --input examples/input --work examples/work --out demo-output
~~~

Read the resulting manuscript and case-specific result. The manuscript text is embedded in paper.markdown byte for byte. In a separate copy, change GAP1.closest_prior to an unknown paper ID and rerun. The build rejects that argument and the prior outputs stay available. Then restore the ID, alter a word in the marked draft, and run check --phase draft to obtain the new hash. Review the actual changed wording and update the review record before attempting a final build.
