"""Write a single movable HTML atlas from a compatible layout and its original PDF."""
import argparse
import base64
from html import escape
from pathlib import Path
import re

from compat_io import atomic_text
from contract import read
from ocr import digest

CSS = """
html{color:#1a2632;background:#f5f7fa;font-family:system-ui,sans-serif}
body{max-width:88rem;margin:auto;padding:1.5rem}
section{margin:2rem 0;border-top:1px solid #bbc7d1}
.spread{display:grid;grid-template-columns:minmax(0,2fr) minmax(16rem,1fr);gap:1.25rem}
.paper{position:relative;align-self:start;border:1px solid #68839a}.paper img{width:100%;display:block}
.mark{position:absolute;pointer-events:none}.mark:target{outline:2px solid #244495;background:#f7bd3055}
.sidebar{max-height:75vh;overflow:auto;min-width:0}a{color:#124a84}
table{border-collapse:collapse;margin:0 0 1rem;background:white}caption{text-align:left;font-weight:bold}
td,th{border:1px solid #a9bacb;padding:.35rem;white-space:pre-wrap}
li{overflow-wrap:anywhere}nav a{display:inline-block;margin-right:.5rem}
@media(max-width:52rem){.spread{display:block}.sidebar{max-height:none}}
"""


def page_specs(spec, count):
    if not spec:
        return range(1, count+1)
    chosen = set()
    for token in spec.split(","):
        match = re.fullmatch(r"(\d+)(?:-(\d+))?", token.strip())
        if not match:
            raise ValueError("supply physical pages such as 1,3-5")
        first, last = int(match[1]), int(match[2] or match[1])
        if not 1 <= first <= last <= count:
            raise ValueError("page number outside the source PDF")
        chosen.update(range(first, last+1))
    return sorted(chosen)


def label(value):
    return " ".join(str(value or "").split())


def link(anchor, value):
    return f'<a href="#{escape(anchor)}">{escape(str(value))}</a>'


def page_entries(record):
    number = record["page"]
    entries = {}
    lines = record["lines"] + record["marginalia"]
    for row in lines:
        entries[row["id"]] = (row["bbox"], row.get("display_text", row["text"]))
    table_parts = []
    handled = set()
    for index, table in enumerate(record["tables"], 1):
        if "bbox" not in table or not table.get("rows"):
            continue
        table_id = f"p{number}:t{index}"
        caption = table.get("caption") or f"表 {index}"
        notes = table.get("footnotes", ())
        entries[table_id] = (table["bbox"], caption)
        handled.add(table_id)
        table_parts.append(f"<table><caption>{link(table_id, caption)}</caption><tbody>")
        coords = table.get("text_cells") or table.get("row_cells", ())
        printed = set()
        for row_index, row in enumerate(table["rows"], 1):
            table_parts.append("<tr>")
            for col, value in enumerate(row, 1):
                box = coords[row_index-1][col-1] if row_index <= len(coords) and col <= len(coords[row_index-1]) else None
                identifier = f"{table_id}:r{row_index}:c{col}"
                if not value:
                    table_parts.append('<td aria-label="原表留空"></td>')
                    continue
                printed.add(label(value))
                if box:
                    entries[identifier] = (box, str(value))
                    handled.add(identifier)
                text = link(identifier, value) if box else escape(str(value))
                table_parts.append("<td>" + text + "</td>")
            table_parts.append("</tr>")
        table_parts.append("</tbody></table>")
        for note_index, note in enumerate(notes, 1):
            identifier = f"{table_id}:n{note_index}"
            entries[identifier] = (note["bbox"], note["text"])
            handled.add(identifier)
            table_parts.append(f'<p>{link(identifier,note["text"])}</p>')
        x0,y0,x1,y1 = table["bbox"]
        for row in lines:
            a,b,c,d = row["bbox"]
            text = label(row.get("display_text", row["text"]))
            same_value = text in printed and x0-2 <= (a+c)/2 <= x1+2 and y0-2 <= (b+d)/2 <= y1+2
            same_caption = text == label(caption) and abs(d-y0) < 45
            same_note = any(text == label(note["text"]) and abs(b-note["bbox"][1]) < 3 for note in notes)
            if same_value or same_caption or same_note:
                handled.add(row["id"])
    for index, box in enumerate(record["images"], 1):
        entries[f"p{number}:i{index}"] = (box, f"图像 {index}")
    entries_html = "<ol>" + "".join(f"<li>{link(key, value)}</li>" for key, (_,value) in entries.items()
                                    if key not in handled) + "</ol>"
    return entries, "".join(table_parts) + entries_html


def write_page(out, page, record, number):
    if page.rotation:
        page.set_rotation(0)
    width, height = record["size"]
    if record["page"] != number or max(abs(page.rect.width-width),abs(page.rect.height-height)) > 1:
        raise ValueError(f"page geometry differs at page {number}")
    png = page.get_pixmap(dpi=108, alpha=False)
    picture = base64.b64encode(png.tobytes("png")).decode("ascii")
    out.write(f'<section id="page-{number}"><h2>第 {number} 页</h2><div class="spread"><div class="paper">')
    out.write(f'<img alt="第 {number} 页原文" src="data:image/png;base64,{picture}">')
    entries, listing = page_entries(record)
    for anchor, (box, _) in entries.items():
        x, y, right, bottom = box
        style = f"left:{x/width:.7%};top:{y/height:.7%};width:{(right-x)/width:.7%};height:{(bottom-y)/height:.7%}"
        out.write(f'<span class="mark" id="{escape(anchor)}" style="{style}"></span>')
    out.write(f'</div><aside class="sidebar">{listing}</aside></div></section>\n')


def export(pdf, layout_path, dest, spec=None):
    from pages import fitz

    if fitz is None:
        raise ValueError("PyMuPDF is needed to render an HTML atlas")
    if dest.suffix.lower() not in {".html", ".htm"} or dest.resolve() in {pdf.resolve(), layout_path.resolve()}:
        raise ValueError("choose an HTML output filename")
    layout = read(layout_path)
    if layout["source_sha256"] != digest(pdf):
        raise ValueError("this layout does not identify the same PDF; parse the source file again")
    with fitz.open(pdf) as doc:
        numbers = page_specs(spec, len(doc))
        records = {item["page"]: item for item in layout["pages"]}
        with atomic_text(dest) as out:
            title = escape(pdf.name)
            out.write(f'<!doctype html><html lang="zh"><head><meta charset="UTF-8"><meta name="viewport" '
                      f'content="width=device-width, initial-scale=1"><title>{title}</title><style>{CSS}</style></head>'
                      f'<body><main><h1>{title}</h1><nav>')
            for number in numbers:
                out.write(link(f"page-{number}", number))
            out.write("</nav>")
            for number in numbers:
                if number not in records:
                    raise ValueError(f"layout is missing page {number}")
                write_page(out, doc[number-1], records[number], number)
            out.write("</main></body></html>\n")
    return len(numbers)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("layout", type=Path)
    cli.add_argument("out", type=Path)
    cli.add_argument("--pages")
    args = cli.parse_args(argv)
    try:
        print(export(args.pdf, args.layout, args.out, args.pages), "source pages")
    except (ImportError, OSError, RuntimeError, ValueError, KeyError, TypeError) as error:
        cli.exit(2, str(error) + "\n")
    return 0
