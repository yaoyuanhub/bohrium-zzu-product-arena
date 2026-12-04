# Formats and dependencies

| Item | Handling |
| --- | --- |
| CSL JSON and Crossref JSON | Read single items, arrays, and nested result lists. Preserve dates, container fields, IDs, names, and pointers. |
| BibTeX | Parse braces, strings, macros and concatenation. Keep issue in number and article ID in eid. |
| RIS, EndNote tagged and RefWorks | Import repeatable names and record tags. Export RIS with C7 for article IDs. |
| PubMed and EndNote XML | Extract the supported named XML paths, authors, institutions and core metadata. |
| Scientific source text | TXT, Markdown, DOCX paragraphs and selected JATS/XML elements. |
| Structured sources | CSV, TSV and JSON. Test conditions in the same row or inherited object context. |
| PDF | Optional PyMuPDF for text blocks, tables, crops and page coordinates. Optional pdftotext provides layout text when PyMuPDF is unavailable. |
| Drafts | Markdown, text, ordinary Word paragraphs and tables, a JATS article with a single ref-list, and self-contained LaTeX or biblatex. |

Built-in styles are `numeric`, `gb2015`, `superscript`, `apa7`, `footnote`, `pandoc` and `latex`. For a required CSL style, use the case-provided CSL and a Pandoc installation with citeproc. Always recheck styles against the venue, especially unusual publication types, multilingual names and reference templates. CSL JSON has the richest representation. RIS and BibTeX round-trip warnings identify fields or roles that did not survive a format.

First check whether optional tools are present. The standard-library workflow runs without installing them. Native Word and Markdown footnotes have real definition and call IDs. Pandoc citeproc's supported inline formatting maps to Word italics, bold, vertical alignment and hyperlinks. A real DOCX preview uses LibreOffice or, on Windows, desktop Word with pywin32 in an available user session.

A self-contained BibLaTeX document with local `refsection` environments and a single safe preamble can receive a missing `references.bib` declaration. Set `tex_bibliography.replace` to the exact old path for an explicitly managed replacement. Explicitly numbered segments can use `tex_bibliography.segment_scopes`, for example `["refsection-1-segment-1"]`, with `defernumbers=true` and the corresponding `\printbibliography[segment=1,resetnumbers=true]`. Other segments share the containing section's numbering.

The PDF preview invokes pdflatex with shell escape disabled and runs Biber between LaTeX stages when required. If a Windows Biber installation needs an ASCII working path, set `CITATION_SYNC_RENDER_ROOT` to a writable ASCII-only directory. The renderer copies the exact TeX and bibliography through a temporary subdirectory. Review `render.log`, plus the TeX log and Biber output when available. Complex Word edits, ambiguous resources, multi-file TeX and ambiguous JATS lists can return a preserved original and a proposed edit.

Official references for implementations and optional tools include [CSL](https://docs.citationstyles.org/en/stable/specification.html), [Pandoc citeproc](https://pandoc.org/MANUAL.html#citation-rendering), [Crossref REST](https://www.crossref.org/documentation/retrieve-metadata/rest-api/), [JATS xref](https://jats.nlm.nih.gov/publishing/tag-library/1.4/element/xref.html), and [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/).
