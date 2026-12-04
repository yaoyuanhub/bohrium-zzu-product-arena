"""Normalize table objects while retaining the source view for every cell."""
from collections import Counter
from html import escape
import re
from statistics import median

CAPTION = re.compile(r"^\s*(?P<kind>fig(?:ure)?[.]?|table|图|表)\s*(?P<id>[A-Z]?\d+(?:[.-]\d+)*[a-z]?|[IVXLCDM]+|[A-Z][.-]\d+|[一二三四五六七八九十]+)(?=\s|[.:：。(（]|$)", re.I)
CONTINUES = re.compile(r"(?i)\bcontinu(?:ed|ation)\b|续表|续")
NOTE = re.compile(r"^(?:[*†‡§]|[a-z][.)]\s|notes?\s*[:.]|注\s*[:：])", re.I)
ROMAN = {"I":1,"V":5,"X":10,"L":50,"C":100,"D":500,"M":1000}


def identifier(kind, label):
    return ("table:" if kind.casefold() in {"table","表"} else "figure:") + label.casefold()


def aliases(key):
    number = key.partition(":")[2]
    output = {key}
    if number and all(c in ROMAN for c in number.upper()):
        scores = [ROMAN[c] for c in number.upper()]
        value = sum(-k if i+1 < len(scores) and k < scores[i+1] else k for i,k in enumerate(scores))
        if 0 < value <= 100:
            output.add(key.partition(":")[0] + ":" + str(value))
    cn = "一二三四五六七八九"
    if number in cn:
        output.add(key.partition(":")[0] + ":" + str(cn.index(number)+1))
    return sorted(output)


def union(boxes):
    coords = list(boxes)
    return ([min(c[0] for c in coords),min(c[1] for c in coords),
             max(c[2] for c in coords),max(c[3] for c in coords)] if coords else None)


def box_for(rect, page):
    return [round(v / side,6) for v,side in zip(rect,[page.width,page.height,page.width,page.height])]


def intersect(a,b):
    return max(a[0],b[0]) < min(a[2],b[2]) and max(a[1],b[1]) < min(a[3],b[3])


def pdf_atoms(page, only=None):
    """Keep contiguous spans including superscript/subscript fragments on their source rows."""
    rows = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            parts = []
            for span in line["spans"]:
                box = box_for(span["bbox"],page.rect)
                if only and not intersect(box,only):
                    continue
                if parts and box[0] - parts[-1]["bbox"][2] > .016:
                    rows.append(collapse(parts))
                    parts = []
                parts.append({"bbox":box,"text":span["text"],"font":span["font"],
                              "size":round(span["size"],3),"flags":span["flags"]})
            if parts and any(p["text"].strip() for p in parts):
                rows.append(collapse(parts))
    return rows


def collapse(parts):
    return {"bbox":union(p["bbox"] for p in parts),"text":"".join(p["text"] for p in parts).strip(),
            "spans":parts}


def ocr_atoms(info):
    return [{"text":word["text"],"bbox":word["bbox"],"spans":[word]}
            for line in info.get("lines",[]) for word in line["words"]]


def grouped_rows(atoms, tolerance=.0077):
    groups = []
    for item in sorted(atoms,key=lambda s:((s["bbox"][1]+s["bbox"][3])/2,s["bbox"][0])):
        y = sum(item["bbox"][1::2])/2
        if groups and y-groups[-1][0] <= tolerance:
            groups[-1][1].append(item)
        else:
            groups.append((y,[item]))
    return groups


def separated(parts, threshold=.028):
    groups = []
    for part in sorted(parts,key=lambda p:p["bbox"][0]):
        if groups and part["bbox"][0]-max(p["bbox"][2] for p in groups[-1]) < threshold:
            groups[-1].append(part)
        else:
            groups.append([part])
    return groups


def line_cells(parts):
    # Keep the order printed by the extractor within each cell, including stacked uncertainty.
    values = []
    for group in grouped_rows(parts,tolerance=.0038):
        ordered = sorted(group[1],key=lambda row:row["bbox"][0])
        entries = []
        for i, item in enumerate(ordered):
            if i and item["bbox"][0]-ordered[i-1]["bbox"][2] > .0035:
                entries.append(" ")
            entries.append(item["text"])
        values.append("".join(entries))
    return "\n".join(values)


def cell(parts, bbox=None, text=None):
    rect = bbox or union(p["bbox"] for p in parts)
    rendered = line_cells(parts) if text is None else text
    return {"text":rendered,"bbox":rect,"spans":[span for p in parts for span in p.get("spans",[])]}


def grid_table(page, native_atoms, grid):
    rows = []
    for row in grid.rows:
        items = []
        for raw in row.cells:
            if raw is None:
                items.append(None)
                continue
            area = box_for(raw,page.rect)
            hits = [atom for atom in native_atoms if area[0]-0.00001 <= sum(atom["bbox"][::2])/2 < area[2]
                    and area[1]-0.00001 <= sum(atom["bbox"][1::2])/2 < area[3]]
            items.append(cell(hits,area))
        if any(item and item["text"] for item in items):
            rows.append(items)
    return {"bbox":box_for(grid.bbox,page.rect),"rows":rows,"method":"ruling_lines"}


def ruled_tables(page, atoms):
    try:
        drawings = page.get_drawings()
        paths = [d for d in drawings if .06 < d["rect"].y0/page.rect.height < .96]
        if sum(len(d["items"]) for d in paths) < 6:
            return []
        if not hasattr(page,"find_tables"):
            return []
        # PyMuPDF's optional layout recommendation should stay outside the JSON CLI stream.
        from contextlib import redirect_stdout
        from io import StringIO
        with redirect_stdout(StringIO()):
            found = page.find_tables(strategy="lines",paths=paths).tables
        items = [grid_table(page,atoms,t) for t in found if t.row_count >= 2 and t.col_count >= 2]
        return [item for item in items if len(item["rows"]) >= 2 and
                sum(bool(c and c["text"]) for c in item["rows"][-1]) >= 2]
    except (RuntimeError,ValueError,TypeError):
        return []


def align_table(atoms, caption, next_top, follow=False):
    """Infer column intervals from repeated left edges after splitting each geometric row."""
    region = caption["bbox"] if caption else [.07,.04,.93,.06]
    x0,_,x1,y1 = region
    candidates = [p for p in atoms if x0-.022 <= p["bbox"][0] <= x1+.03
                  and y1-.002 <= p["bbox"][1] < min(next_top, y1+.40)
                  and p["text"] and not NOTE.match(p["text"])]
    initial = []
    for y, parts in grouped_rows(candidates):
        split = separated(parts)
        if initial and (y-initial[-1][0] > .031 or len(split) < 2):
            # A separate half-height baseline can be part of an uncertainty cell.
            if len(split) == 1 and y-initial[-1][0] < .010 and split[0][0]["bbox"][0] > x0+.16:
                initial[-1][1][-1].extend(split[0])
                continue
            break
        if len(split) >= 2 and (initial or y-y1 < (.13 if follow else .075)):
            initial.append((y,split))
    if len(initial) < 2:
        return None
    widths = Counter(len(group) for _,group in initial)
    ncol,nrows = widths.most_common(1)[0]
    if nrows < 2 or ncol > 20:
        return None
    sample = [clusters for _,clusters in initial if len(clusters) == ncol]
    starts = [median(group[i][0]["bbox"][0] for group in sample) for i in range(ncol)]
    if any(b-a < .028 for a,b in zip(starts,starts[1:])):
        return None
    if len(sample) >= 3 and any(
        sum(abs(row[i][0]["bbox"][0]-starts[i]) <= .055 for row in sample) < len(sample)*.67
        for i in range(ncol)
    ):
        return None
    rows = []
    for _, groups in initial:
        if len(groups) != ncol:
            break
        rows.append([cell(group) for group in groups])
    if len(rows) < 2 or not any(re.search(r"\d",c["text"]) for row in rows for c in row[1:]):
        return None
    return {"bbox":union(c["bbox"] for row in rows for c in row),"rows":rows,"method":"repeated_column_alignment",
            "column_starts":[round(x,6) for x in starts]}


def uncaptioned_alignment(atoms):
    """Return the first repeated label-and-value band with enough short, numeric cells."""
    for _, parts in grouped_rows(atoms):
        clusters = separated(parts)
        if not 2 <= len(clusters) <= 8:
            continue
        left, right = clusters[0],clusters[-1]
        label = " ".join(part["text"] for part in left)
        base = union(part["bbox"] for part in parts)
        if len(label) > 44 or base[1] < .09 or base[3] > .86:
            continue
        region = {"bbox":[base[0],base[1]-.007,base[2],base[1]-.007]}
        aligned = align_table(atoms,region,min(.93,base[1]+.30))
        if not aligned or len(aligned["rows"]) < 4:
            continue
        body = aligned["rows"][1:]
        score = sum(1 for row in body if len(row[0]["text"]) <= 44 and re.fullmatch(
            r"\s*[−+-]?\d+(?:[.,]\d+)?(?:\s*[%A-Za-z]+)?\s*",row[1]["text"]))
        if score >= len(body)*.75:
            return aligned
    return None


def is_header(row):
    joined = " ".join(c["text"] for c in row if c)
    return bool(joined) and not re.search(r"\d|[−±]",joined)


def key_of(row):
    return tuple(re.sub(r"\s+"," ",c["text"].strip().casefold()) if c else "" for c in row)


def write_table(tables, blocks, add, key, caption_loc, data, number, section, version, printed, update=None):
    previous = tables.get(key)
    if previous and not update:
        key = f"{key}@p{number}"
    table = previous if previous and update else {
        "id":key,"aliases":aliases(key),"caption":caption_loc,"title":blocks.get(caption_loc,{}).get("text"),
        "pages":[],"rows":[],"headers":[],"notes":[],"review":[]}
    rows = data["rows"]
    ncol = max(len(row) for row in rows)
    table["column_count"] = ncol
    header_signature = {tuple(head["signature"]) for head in table["headers"]}
    header_levels = 0
    for numeric, row in enumerate(rows,1):
        if numeric == 1 and not is_header(row) and row[0] and row[0]["text"] in {"Parameter","Metric","Measure"}:
            header_levels += 1
        elif numeric <= 4 and is_header(row) and header_levels == numeric-1:
            header_levels += 1
        else:
            break
    page = {"page":number,"bbox":data["bbox"],"method":data["method"],
            "view":data.get("view","pymupdf-table-v1"),"continuation":update}
    table["pages"].append(page)
    table["column_starts"] = data.get("column_starts") or table.get("column_starts", [])
    for ordinal, content in enumerate(rows,1):
        signature = key_of(content)
        header = ordinal <= header_levels or signature in header_signature
        rowid = f"pdf-table:{key.split(':',1)[1]}:p{number}:r{ordinal}"
        row = {"id":rowid,"physical_page":number,"source_row":ordinal,"cells":[],
               "kind":"header" if header else "data","bbox":union(c["bbox"] for c in content if c)}
        cell_texts = []
        for index,item in enumerate(content,1):
            if item is None:
                row["cells"].append(None)
                cell_texts.append("")
                continue
            loc = f"{rowid}:c{index}"
            headers = []
            if not header:
                cx = sum(item["bbox"][::2])/2
                for layer in table["headers"]:
                    for ref in layer["cells"]:
                        if not ref:
                            continue
                        source = blocks[ref]
                        if source["bbox"][0] <= cx <= source["bbox"][2] or source["column"] == index:
                            headers.append(ref)
            flags = ["verify_table_symbol_on_original"] if re.search(r"[þ\ufffd]",item["text"]) else []
            if data.get("ocr"):
                flags.append("ocr_requires_original_check")
            meta = dict(bbox=item["bbox"], physical_page=number, printed_label=printed, view=page["view"],
                        extractor_version=version, table_id=key,row_id=rowid,column=index,row=ordinal,
                        headers=list(dict.fromkeys(headers)),flags=flags)
            add(blocks,loc,item["text"],section,"table_header" if header else "table_cell",**meta)
            row["cells"].append(loc)
            cell_texts.append(item["text"])
            blocks[loc]["spans"] = item["spans"]
            if data.get("ocr"):
                blocks[loc]["ocr"] = data["ocr"]
        add(blocks,rowid," | ".join(cell_texts),section,"table_row",bbox=row["bbox"],physical_page=number,
            printed_label=printed,view=page["view"],extractor_version=version,table_id=key,row_id=rowid,
            row=ordinal,columns=row["cells"],flags=["verify_table_row_against_original"])
        if data.get("ocr"):
            blocks[rowid]["ocr"] = data["ocr"]
        if header:
            repeated = signature in header_signature
            table["headers"].append({"row_id":rowid,"cells":row["cells"],"signature":list(signature),
                                     "repeated":repeated,"page":number})
        else:
            label = cell_texts[0]
            if not label and table["rows"] and table["rows"][-1]["physical_page"] == number-1:
                prior = table["rows"][-1]
                row["continues_row"] = prior["id"]
                table["review"].append({"page":number,"row":rowid,"issue":"Possible split row; verify both regions."})
            row["label"] = label
            table["rows"].append(row)
    tables[key] = table
    return table


def tabulate_document(doc):
    """Use a common table directory for JATS and delimited text as well as PDFs."""
    if "tables" in doc:
        return doc["tables"]
    source = doc["blocks"]
    cells = [b for b in source.values() if "row" in b and "column" in b and doc["view"] in {"csv-v1","tsv-v1"}]
    if cells:
        grouped = {}
        for loc,b in source.items():
            grouped.setdefault(b["row"],[]).append(loc)
        rows = [{"id":f"row:{i}","source_row":i,"cells":grouped[i],"label":source[grouped[i][0]]["text"]}
                for i in sorted(grouped)]
        return {"table:1":{"id":"table:1","title":doc["file"],"aliases":["table:1"],
                           "headers":[rows[0]],"rows":rows[1:],"notes":[],"pages":[]}}
    by_table = {}
    for loc,b in source.items():
        if not loc.startswith("jats:") or "/tr:" not in loc:
            continue
        parent = re.split(r"/(?:thead|tbody|tfoot)/tr:|/tr:",loc)[0]
        table = by_table.setdefault(parent,{"id":parent,"caption":None,"title":None,"aliases":[parent],
                                            "headers":[],"rows":[],"notes":[],"pages":[]})
        tokens = b.get("cells",[])
        parts = []
        position = 0
        for value in tokens:
            parts.append({"text":value,"locator":loc,"start":position,"end":position+len(value)})
            position += len(value)+3
        data = {"id":loc,"label":tokens[0] if tokens else None,"cells":parts,"source_row":len(table["rows"])+1}
        table["headers" if "/thead/" in loc else "rows"].append(data)
    for parent,table in by_table.items():
        label = CAPTION.match(parent.rsplit("/",1)[-1])
        if label:
            table["aliases"].extend(aliases(identifier("table",label["id"])))
        for loc,block in source.items():
            if loc.startswith(parent+"/"):
                if block["kind"] == "caption":
                    table.update(caption=loc,title=block["text"])
                elif block["kind"] == "table_note":
                    table["notes"].append(loc)
    return by_table


def table_text(records, fmt):
    if fmt == "html":
        output = ["<!doctype html><meta charset=utf-8><title>Source tables</title>"]
        for item in records:
            table = item["table"]
            output.append(f'<section><h2>{escape(item["file"])} · {escape(table["id"])}</h2><table border="1">')
            if table.get("title"):
                output.append(f'<caption>{escape(table["title"])}</caption>')
            for row in item["rows"]:
                tag = "th" if row["kind"] == "header" else "td"
                output.append("<tr>"+"".join(f"<{tag}>{escape(c.get('text','')) if c else ''}</{tag}>" for c in row["cells"])+"</tr>")
            output.append("</table></section>")
        return "\n".join(output)+"\n"
    result = []
    for item in records:
        result.append("## "+item["file"]+" / "+item["table"]["id"])
        for row in item["rows"]:
            result.append("- "+row["id"]+" | "+" | ".join(c.get("text","").replace("\n"," ") if c else "" for c in row["cells"]))
    return "\n".join(result)+"\n"


def match_tables(doc, requested):
    for table in tabulate_document(doc).values():
        if requested == "all" or requested == table["id"] or requested in table.get("aliases",[]):
            yield table


def materialize(doc, table, row_query=None, column=None):
    blocks = doc["blocks"]
    rows = []
    for category in ("headers","rows"):
        for item in table[category]:
            row_id = item.get("id") or item["row_id"]
            if row_query and category != "headers" and row_query not in (row_id,str(item.get("source_row"))):
                continue
            if row_query and category == "headers":
                continue
            cells = []
            for ordinal, value in enumerate(item["cells"],1):
                if column and ordinal != column:
                    continue
                if isinstance(value,str):
                    cell = blocks[value]
                    cells.append({"locator":value, **{k:cell[k] for k in
                                  ("text","physical_page","bbox","headers","notes","spans","view","column")
                                  if k in cell}})
                else:
                    cells.append(value)
            rows.append(dict(item,id=row_id,kind="header" if category=="headers" else "data",cells=cells))
    return {"file":doc["file"],"source_sha256":doc["sha256"],"table":table,"rows":rows,
            "row_found":not row_query or any(r["kind"]=="data" for r in rows)}
