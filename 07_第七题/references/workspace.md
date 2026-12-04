# Workspace and recovery

Use Python 3.10 or newer. Keep working directories and the output separate from the original input list. When a new manuscript is required, copy the original case folder into work and add the authored draft there. Store the resulting editable manuscript, reference list and `result.json` in the requested output. Case inputs and final snapshots may carry material with sharing constraints. Follow the case's handling requirements.

Prepare writes `session.json`, `cards.json`, `plan-base.json`, `fields-index.json`, `field-review.json`, `review.md`, `decisions.json` and source extracts. Repreparing after input changes saves prior decisions to `previous-decisions-N.json`. Review changed positions before reusing them. A checkpoint provides a partial editable copy. Run finish after completing the decisions.

Finish writes the editable result, `references.md`, `library.json`, `changes.diff` for edits, `author-review.md`, `field-evidence.json`, `ledger.json` and `result.json`. Catalog also exports RIS and BibTeX. `audit/` holds the reviewed plan, fingerprints, copies of inputs used by replay, and selected images or receipts. If a contract requires a different filename, create the requested artifact through a real attachment or adapt the plan and rerun.

Both publication and verification take an output lock. Staged files are written on the same filesystem. Publication uses a rollback area and commits the result record last. Existing unmanaged files are preserved. A failed write attempt records the latest error in `.citation-sync-failure.json`. If an interrupted process leaves a lock, check the recorded host and PID, recover any staging files required for diagnostics, then remove the stale lock and rerun.

`complete` means no outstanding issue is recorded. `partial` has usable outputs and recorded gaps. `failed` indicates a write error or unsatisfied contract. `verify` reopens files and replays from the snapshot. Check the author's requirements and source semantics, especially version changes and indirect claims.
