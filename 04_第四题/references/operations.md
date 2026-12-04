# Command reference

Run with Python 3.9+. All examples use a skill directory as the current working directory.

- `study.py load --input INPUT --work WORK --out OUT [--file original.pdf] [--exact-fields]` loads a declared case. Save batches and reuse the same WORK to resume.
- `study.py read --work WORK --file S1 --locator pdf-page:2,pdf-page:3 --part 1` filters by source, grouped work (`--paper W1`), section, locator and span. Follow `next_part` using the same filter and limit.
- `study.py render --work WORK --file S1 --page 3` renders the original physical page using pdftoppm or PyMuPDF. Add `--ocr eng` when the flagged page needs it and Tesseract is available. The OCR text is a separate reading aid. Use a visual witness to record what you verified on the source page.
- `study.py build --work WORK --fields answers.json [--checkpoint] [--rdf trig] [--claims-export csv]` validates and delivers. `--result` accepts a complete custom candidate instead of fields. The ledger, quality and candidate stay under WORK. Recheck `delivered`, the output file and any remaining contract errors.
- `study.py budget --work WORK --requests N` accepts an observed model request count. When unknown, omit it. Monitor at 10 requests or 150 seconds remaining.
- `replay.py WORK/ledger.json --root INPUT` checks file hashes, extractor versions, exact anchor text and frequency selections. A visual pending count requires human inspection of the corresponding region.
- `nanopub.py index --input INPUT --output index.json`, then `nanopub.py find --index index.json --quote "exact excerpt"` can be used independently. `build` takes `--case`, `--index`, `--draft` and `--output` plus optional `--state` and `--quality`. `project`, `check` and `deliver` take `--case` and `--ledger`; use each command's help for result paths.
- `nanopub.py rates --table frequencies.csv --selector selector.json` recomputes table aggregates. Selector shape follows below.

```json
{"group":"arm","stratum":"tier","outcome":"result","count":"n","event":"yes","complement":"no","where":{"window":"week 2"}}
```

Rates are decimal proportions. A pooled rate sums the events and eligible counts before dividing. An equal-strata rate averages the per-stratum rates, with one weight per stratum. The selector records each exact row, column and cell. Check event, complement, subgroup and period before calling it.

PDF extraction uses physical pages and available printed labels. In layout views, page-wide text can interleave columns, figures and tables. Confirm affected passages on the original render. Empty pages and standalone images remain visual-review items. JATS table locator strings identify captions, header rows, body rows and notes. Read header spans and notes explicitly to resolve complex or continued tables. JSON locations use RFC 6901 escaping; JSONL prefixes each pointer with the zero-based record index.

If `jsonschema` is missing, recover by installing it or review the recorded field checks. Advanced constraints requiring the validator halt the candidate. RDFLib supports JSON-LD and round-trip validation of the emitted quads. The standard-library route exports TriG and N-Quads. Install optional tools in the execution environment if available. Unknown custom artifacts must be produced and verified by the case-specific workflow.
