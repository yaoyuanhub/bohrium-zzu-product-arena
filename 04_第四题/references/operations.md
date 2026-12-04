# Command reference

Run with Python 3.9+. All examples use a skill directory as the current working directory.

- `study.py load --input INPUT --work WORK --out OUT [--file original.pdf] [--exact-fields]` loads a declared case. Save batches and reuse the same WORK to resume.
- `study.py read --work WORK --file S1 --locator pdf-page:2,pdf-page:3 --part 1` filters by source, grouped work (`--paper W1`), section, locator and span. Select captions with `--figure figure:4` or `--figure table:2` from the load outline. Follow `next_part` using the same filter and limit.
- `study.py read --work WORK --file S1 --table table:i --row ROW --cell 2` returns exact table coordinates and text. Use `--table table:i` for the whole table, `--table-rows 40 --part 2` for paged JSON, or `--format html` and redirect stdout for a readable table. Queries also accept `--page N`, `--paragraph PID`, `--object equation:1` and `--panel left`.
- `study.py load --input INPUT --work WORK --out OUT --ocr-lang eng --ocr-dpi 240 --ocr-seconds 90` automatically tries OCR on scanned content. Use `--ocr-pages 1,3-5`, `--ocr-region 2:.1,.15,.9,.65` or `--no-ocr` as needed. OCR words, lines, confidence and render references are in the index. Supplying both original observed values and visual regions gives independent checks on transcription.
- `study.py render --work WORK --file S1 --page 3` renders the original physical page using pdftoppm or PyMuPDF. Add `--ocr eng` with optional `--region .1,.1,.8,.4` to transcribe a flagged page with Tesseract and Pillow for crops. Check OCR status and low-confidence numbers in the render before recording a visual witness.
- `study.py build --work WORK --fields answers.json [--checkpoint] [--rdf trig] [--claims-export csv]` validates and delivers. `--result` accepts a complete custom candidate instead of fields. The ledger, quality and candidate stay under WORK. Recheck `delivered`, the output file and any remaining contract errors.
- `study.py build --work WORK --export-all` validates and writes the result, CSV, JSONL, JSON diagnostics, table JSON and HTML, Markdown report, TriG, N-Quads and JSON-LD. Install RDFLib for JSON-LD and comparing all three quad streams.
- `study.py budget --work WORK --requests N` accepts an observed model request count. When unknown, omit it. `WORK/metrics.json` records study command duration, first evidenced delivery, latest complete delivery and any model requests provided by the caller. Monitor at 10 requests or 150 seconds remaining.
- `replay.py WORK/ledger.json --root INPUT` checks file hashes, extractor versions, exact anchor text and frequency selections. A visual pending count requires human inspection of the corresponding region.
- `nanopub.py index --input INPUT --output index.json`, then `nanopub.py find --index index.json --quote "exact excerpt"` can be used independently. `build` takes `--case`, `--index`, `--draft` and `--output` plus optional `--state` and `--quality`. `project`, `check` and `deliver` take `--case` and `--ledger`; use each command's help for result paths.
- `nanopub.py vocabulary` shows controlled relations and aliases. Source-level optional dependencies include PyMuPDF for geometry, pypdf or pdftotext for legacy page extraction, and Tesseract with language data. The OCR runner accepts the Tesseract executable or the tesserocr Python binding with Pillow and `NANOPUB_TESSDATA` pointing to language data. The engine, binding version when available, render fingerprint, DPI, language, normalized region and word confidence are recorded. Use the same view and OCR configuration to replay the original.
- `nanopub.py rates --table frequencies.csv --selector selector.json` recomputes table aggregates. Selector shape follows below.

```json
{"group":"arm","stratum":"tier","outcome":"result","count":"n","event":"yes","complement":"no","where":{"window":"week 2"}}
```

Rates are decimal proportions. A pooled rate sums the events and eligible counts before dividing. An equal-strata rate averages the per-stratum rates, with one weight per stratum. The selector records each exact row, column and cell. Check event, complement, subgroup and period before calling it.

PDF extraction retains physical pages and existing anchor IDs. When PyMuPDF supplies coordinates, `pdf-block:PAGE:BLOCK` and `S1.Bn` address reading units with normalized bounds, physical page, available printed label, extractor version and a page-text mapping when identifiable. Inspect the original page for column transitions, captions, symbols and continued table headings. JATS table locators identify caption, header, body and note blocks. JSON locations use RFC 6901 escaping; JSONL prefixes each pointer with its zero-based record index.

If `jsonschema` is missing, recover by installing it or review the recorded field checks. Advanced constraints requiring the validator halt the candidate. RDFLib supports JSON-LD and round-trip validation of the emitted quads. The standard-library route exports TriG and N-Quads. Install optional tools in the execution environment if available. Unknown custom artifacts must be produced and verified by the case-specific workflow.
