"""Build a portable HTML atlas with local page images and clickable evidence."""
import base64
from html import escape
import math
import time
from urllib.parse import quote

from contract import read
from ocr import poppler_raster, ppm_png
from values import all_cells

CSS = """
body{margin:2rem auto;padding:0 1rem;max-width:80rem;font:1rem system-ui;color:#182230}
section{margin:2rem 0;border-top:1px solid #cbd5e1}
a{color:#154695}
.columns{display:grid;grid-template-columns:minmax(0,2fr) minmax(16rem,1fr);gap:1rem;align-items:start}
.paper{position:relative}.paper img{display:block;width:100%;height:auto}
.box{position:absolute;pointer-events:none}.box:target{outline:2px solid #1558d6;background:#4797ff38}
table{border-collapse:collapse;margin:.5rem 0 1rem;width:100%;font-size:.88rem}
td,th{border:1px solid #b0bfd1;padding:.35rem;text-align:left;white-space:pre-wrap}
.notes{margin:.3rem 0 1rem;font-size:.88rem}
ol{margin:0;padding:0 0 0 1.5rem;max-height:42rem;overflow:auto}
li{margin:.35rem 0;overflow-wrap:anywhere}.kind{color:#475569;font-size:.85rem}
@media(max-width:46rem){.columns{display:block}ol{max-height:20rem}}
"""


def regions(page):
    by_line = {line["id"]:line for line in page["lines"]}
    same = {key for table in page["tables"] for cell in all_cells(table)
            for key in cell["line_ids"] if key in by_line and cell["box"]==by_line[key]["box"]
            and cell["text"]==by_line[key]["text"]}
    for line in page["lines"]:
        if line["id"] not in same:
            yield line["id"], line["box"], line["role"], line.get("display_text", line["text"])
    for block in page["blocks"]:
        if len(block["line_ids"])>1:
            yield block["id"],block["box"],"paragraph",block["display_text"]
    for table in page["tables"]:
        yield table["id"], table["box"], "table", table.get("caption", "Table")
        for cell in all_cells(table):
            label = f'Row {cell["row"]}, column {cell["col"]}'
            if cell["text"]:
                label += " · " + cell["text"]
            yield cell["id"], cell["box"], "cell", label
    for eq in page["equations"]:
        yield eq["id"], eq["box"], "equation candidate", eq["display_text"]
    for image in page["images"]:
        yield image["id"], image["box"], "image region", image.get("ocr", "Inspect source region")


def overlay(box, width, height):
    if not box or not all(math.isfinite(v) for v in box):
        return None
    left, top = max(0, box[0]), max(0, box[1])
    right, bottom = min(width, box[2]), min(height, box[3])
    if right <= left or bottom <= top:
        return None
    return (f"left:{left/width:.5%};top:{top/height:.5%};"
            f"width:{(right-left)/width:.5%};height:{(bottom-top)/height:.5%}")


def table_html(table, links, lines, cross_page):
    parts = [f'<h3>{escape(table.get("caption","Table "+str(table["ordinal"])))}</h3><table>']
    for row in sorted({cell["row"] for cell in table["cells"]}):
        parts.append("<tr>")
        for cell in sorted((cell for cell in table["cells"] if cell["row"]==row),key=lambda cell:cell["col"]):
            if cell.get("state") in {"merged","rule_artifact"}:
                continue
            tag = "th" if cell.get("is_header") else "td"
            value = escape(cell.get("display_text",cell["text"])) or "&nbsp;"
            if cell["id"] in links:
                value = f'<a href="#{escape(cell["id"])}">{value}</a>'
            heading = cell.get("heading_anchor")
            if heading in cross_page and cell["id"].split("-t")[0]!=heading.split("-t")[0]:
                value += f' <a href="#{escape(heading)}">header</a>'
            parts.append(f'<{tag} rowspan="{cell["rowspan"]}" colspan="{cell["colspan"]}">{value}</{tag}>')
        parts.append("</tr>")
    parts.append("</table>")
    for key in table.get("footnotes",[]):
        if key in lines:
            value = escape(lines[key]["text"])
            label = f'<a href="#{escape(key)}">{value}</a>' if key in links else value
            parts.append(f'<p class="notes">{label}</p>')
    return parts


def build(pdf, doc, out, numbers, dest, embed=False, pdf_path=None):
    by_page = {item["number"]: item for item in doc["pages"]}
    missing = sorted(set(numbers) - by_page.keys())
    if missing:
        raise ValueError(f"extract these pages before building the atlas: {missing}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    image_dir = dest.parent / (dest.stem + "-pages")
    if not embed:
        image_dir.mkdir(exist_ok=True)
    if embed and len(numbers)>24:
        raise ValueError("embedded atlas is limited to 24 pages; split the page list or omit --embed")
    selected = {num:read(out/by_page[num]["file"]) for num in numbers}
    overlay_ids = set()
    image_bytes = 0
    renders={}
    for num,data in selected.items():
        coordinate_match=data["coordinate_system"]=="unrotated crop, top-left, PDF points"
        if pdf is None:
            ppm,pixels,bounds,_=poppler_raster(pdf_path,num,data["width"],data["height"],time.monotonic()+35)
            coordinate_match=bool(bounds) and data["coordinate_system"]=="Poppler displayed page, top-left, PDF points"
            renders[num]=(ppm_png(ppm,pixels),coordinate_match)
        elif coordinate_match:
            page=pdf[num-1]
            page.set_rotation(0)
            coordinate_match=abs(page.rect.width-data["width"])<=1 and abs(page.rect.height-data["height"])<=1
        if coordinate_match:
            overlay_ids.update(key for key,box,_,_ in regions(data) if overlay(box,data["width"],data["height"]))
    layout=read(out/doc["layout"]) if doc.get("layout") else {}
    figure_index=layout.get("figure_table_index",[])
    html = ['<!doctype html><html lang="en"><meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            '<title>PDF evidence atlas</title><style>', CSS, '</style><body>',
            '<h1>PDF evidence atlas</h1><p>', escape(doc["path"]), '</p>',
            '<p>Select a source item to show its measured region. Page numbers count from the beginning of the PDF.</p>']
    for number in numbers:
        data = selected[number]
        if data["page"]!=number:
            raise ValueError("stored evidence points to the wrong physical page")
        if pdf is None:
            payload,coordinate_match=renders.pop(number)
        else:
            page=pdf[number-1]
            coordinate_match=data["coordinate_system"]=="unrotated crop, top-left, PDF points"
            if coordinate_match:
                page.set_rotation(0)
                coordinate_match=abs(page.rect.width-data["width"])<=1 and abs(page.rect.height-data["height"])<=1
            scale=min(1.75,1700/max(page.rect.width,page.rect.height))
            pix=page.get_pixmap(dpi=max(1,round(72*scale)),alpha=False)
            payload=pix.tobytes("png")
        image_path = image_dir / f"p{number:04}.png"
        if embed:
            image_bytes+=len(payload)
            if image_bytes>12*1024*1024:
                raise ValueError("embedded page images exceed 12 MiB before base64; split the atlas or omit --embed")
            url="data:image/png;base64,"+base64.b64encode(payload).decode("ascii")
        else:
            image_path.write_bytes(payload)
            url=quote(image_path.relative_to(dest.parent).as_posix())
        html.extend([f'<section><h2>Physical page {number}</h2>',
                     f'<p>{escape(data["coverage"]["kind"])}</p>',
                     '<div class="columns"><div class="paper">',
                     f'<img src="{url}" alt="Original PDF page {number}">'])
        entries, links = [], set()
        for raw_id, box, kind, value in regions(data):
            evidence_id = escape(raw_id)
            style = overlay(box, data["width"], data["height"]) if coordinate_match else None
            label = escape(value)
            if style:
                links.add(raw_id)
                html.append(f'<span class="box" id="{evidence_id}" style="{style}" aria-hidden="true"></span>')
                label = f'<a href="#{evidence_id}">{label}</a>'
            if kind!="cell" or "-v" in raw_id:
                entries.append(f'<li><span class="kind">{escape(kind)} · {evidence_id}</span> {label}</li>')
        html.append('</div><div>')
        if not coordinate_match:
            html.append('<p>Coordinates do not match this rendered page. Compare the text with the displayed page.</p>')
        folio = data["folio"]
        html.append('<p>Printed: '+escape(folio["printed"] or folio["status"])+
                    ' · PDF label: '+escape(folio["pdf_label"] or "none")+'</p>')
        lines = {line["id"]:line for line in data["lines"]}
        for table in data["tables"]:
            html.extend(table_html(table,links,lines,overlay_ids))
        for obj in figure_index:
            anchors = [*obj["captions"],*obj["mentions"]]
            if not any(anchor["physical_page"]==number for anchor in anchors):
                continue
            references = []
            for anchor in anchors:
                label=f'{obj["kind"]} {obj["number"]}, p. {anchor["physical_page"]}'
                if anchor["id"] in overlay_ids:
                    label=f'<a href="#{escape(anchor["id"])}">{escape(label)}</a>'
                references.append(label)
                for region in anchor.get("regions",[]):
                    if region["id"] in overlay_ids:
                        references.append(f'<a href="#{escape(region["id"])}">source region</a>')
            if references:
                html.append('<p class="notes">'+', '.join(references)+'</p>')
        html.extend(["<ol>",*entries,"</ol></div></div></section>"])
    html.append('</body></html>')
    tmp=dest.with_suffix(dest.suffix+".tmp")
    tmp.write_text("\n".join(html)+"\n",encoding="utf-8")
    tmp.replace(dest)

if __name__=="__main__":
    from compat_atlas import main

    raise SystemExit(main())
