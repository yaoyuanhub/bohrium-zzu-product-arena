"""Attach visual roles, line IDs and physical cell geometry to native PDF text."""
from collections import Counter
from statistics import median
import re

CAPTION = re.compile(r"^\s*(?P<kind>table|tab\.|fig(?:ure)?\.?|[图表])\s*(?P<num>[A-Z]?\d+(?:[.-]\d+)*|[IVXLC]+)\b", re.I)
SECTION = re.compile(r"^(?:(?:\d+(?:\.\d+)*\.?|[IVXLC]+\.)\s+\S|第[一二三四五六七八九十\d]+[章节])")
HEADING = re.compile(r"^(abstract|摘要|references|bibliography|参考文献|acknowledg[e]?ments?|appendix(?:\s+[A-Z])?)\s*[:：]?$", re.I)


def union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def contains_center(outer, inner):
    return (outer[0] <= (inner[0] + inner[2]) / 2 <= outer[2]
            and outer[1] <= (inner[1] + inner[3]) / 2 <= outer[3])


def near_rows(lines):
    rows = []
    for line in sorted(lines, key=lambda ln: (ln["box"][1], ln["box"][0])):
        y = (line["box"][1] + line["box"][3]) / 2
        match = next((r for r in reversed(rows[-3:]) if abs(r[0]-y) < max(3, line.get("size", 10)*0.55)), None)
        if match is None:
            rows.append((y, [line]))
        else:
            match[1].append(line)
    return [sorted(items, key=lambda ln: ln["box"][0]) for _, items in rows]


def horizontal_rules(page):
    rules = []
    for path in page.get_drawings():
        for item in path["items"]:
            if item[0] == "l":
                a, b = item[1:3]
                if abs(a.y-b.y) < 1.5 and abs(a.x-b.x) > 45:
                    rules.append((min(a.x,b.x), a.y, max(a.x,b.x)))
            elif item[0] == "re":
                rect = item[1]
                if rect.width > 45 and rect.height < 3:
                    rules.append((rect.x0, rect.y0, rect.x1))
    return rules


def formatted_cell(row, col, box, text, lines, rowspan=1, colspan=1):
    return dict(row=row, col=col, box=list(box), text=text, rowspan=rowspan, colspan=colspan,
                line_ids=[ln["id"] for ln in lines if contains_center(box, ln["box"])])


def ruled_tables(page, lines):
    finder = getattr(page, "find_tables", None)
    if not finder:
        return []
    tables = []
    for table in finder().tables:
        if min(table.row_count, table.col_count) < 2:
            continue
        values = table.extract()
        xs = sorted(set(round(x, 1) for b in table.cells if b for x in (b[0], b[2])))
        ys = sorted(set(round(y, 1) for b in table.cells if b for y in (b[1], b[3])))
        cells = []
        for r, row in enumerate(table.rows):
            for c, b in enumerate(row.cells):
                if b is not None:
                    cells.append(formatted_cell(r+1, c+1, b, values[r][c] or "", lines,
                        1+sum(b[1]+1 < y < b[3]-1 for y in ys),
                        1+sum(b[0]+1 < x < b[2]-1 for x in xs)))
        tables.append(dict(box=list(table.bbox), method="ruled_grid", cells=cells))
    return tables


def band_tables(page, lines, existing):
    """Recover alignment for captioned tables bounded by wide horizontal rules."""
    rules = horizontal_rules(page)
    result = []
    for cap in lines:
        if cap["role"] != "table_caption":
            continue
        start = cap["box"][1]
        near = [r for r in rules if start <= r[1] <= start+85 and r[0]-45 <= cap["box"][0] <= r[2]]
        if not near:
            continue
        top = min(near, key=lambda r: (r[1], r[0]-r[2]))
        peers = sorted(r[1] for r in rules if abs(r[0]-top[0]) < 4 and abs(r[2]-top[2]) < 4 and r[1] >= top[1])
        bottom = peers[0]
        for y in peers[1:]:
            if y-bottom > 125:
                break
            bottom = y
        box = [top[0]-2, top[1]-1, top[2]+2, bottom+1]
        if bottom-top[1] < 12 or any(contains_center(t["box"],box) for t in existing+result):
            continue
        rows = near_rows([ln for ln in lines if contains_center(box, ln["box"])])
        # Prefer recurrent multi-cell rows; short parent headers are allowed.
        counts = Counter(len(r) for r in rows if len(r) >= 2)
        if not counts:
            continue
        ncols, freq = counts.most_common(1)[0]
        if freq < 2:
            continue
        guides = [median((row[c]["box"][0]+row[c]["box"][2])/2 for row in rows if len(row)==ncols)
                  for c in range(ncols)]
        cells = []
        for r, row in enumerate(rows, 1):
            assigned = {}
            for ln in row:
                mid = (ln["box"][0]+ln["box"][2])/2
                c = min(range(ncols), key=lambda i:abs(guides[i]-mid))
                assigned.setdefault(c, []).append(ln)
            for c, group in assigned.items():
                b = union([ln["box"] for ln in group])
                cells.append(formatted_cell(r,c+1,b," ".join(ln["text"] for ln in group),group))
        header_end=next((y for y in peers if y>top[1]+4),None)
        if header_end and header_end<bottom:
            for cell in cells:
                b=cell["box"]
                if b[3]>header_end+1:
                    continue
                cell["header_candidate"]=True
                # A short underline provides the horizontal extent of a parent header.
                marks=[r for r in rules if b[3]-2<=r[1]<=b[3]+6 and
                       r[0]<=0.5*(b[0]+b[2])<=r[2] and r[2]-r[0]<0.85*(box[2]-box[0])]
                if marks:
                    a,_,z=min(marks,key=lambda r:r[2]-r[0])
                    cols=[i+1 for i,g in enumerate(guides) if a<=g<=z]
                    if cols:
                        cell.update(col=cols[0],colspan=len(cols))
        result.append(dict(box=box, cells=cells, method="aligned_text_review_headers",
                           caption_id=cap["id"], number=cap.get("number"),
                           limitation="Inferred columns. Inspect visual parent headers, empty and merged cells."))
    return result


def tag_lines(lines):
    sizes = [ln["size"] for ln in lines if ln.get("size")]
    body = median(sizes) if sizes else 10
    for ln in lines:
        s = ln["text"].strip()
        caption = CAPTION.match(s)
        role = "text"
        if caption:
            role = "table_caption" if caption["kind"].lower() in ("table","tab.","表") else "figure_caption"
            ln["number"] = caption["num"]
        elif HEADING.match(s) or (len(s)<110 and SECTION.match(s) and (ln.get("bold") or ln.get("size",0)>=body)):
            role = "heading"
        elif re.search(r"[=∑∫√≈≤≥∂∝]",s) or re.match(r"^\(\s*\d+[a-z]?\s*\)$",s):
            role = "formula_candidate"
        elif len(s)<120 and ln.get("size",0)>body*1.22:
            role = "heading_candidate"
        ln["role"] = role


def decorate_tables(tables, lines, page_id):
    caps = [ln for ln in lines if ln["role"]=="table_caption"]
    for i,t in enumerate(tables,1):
        t["id"] = f"{page_id}-t{i}"
        x0,y0,x1,y1 = t["box"]
        nearby = [ln for ln in caps if ln["box"][0]<x1 and ln["box"][2]>x0
                  and min(abs(ln["box"][3]-y0),abs(ln["box"][1]-y1))<90]
        if nearby:
            cap = min(nearby,key=lambda ln:min(abs(ln["box"][3]-y0),abs(ln["box"][1]-y1)))
            t.update(caption_id=cap["id"],number=cap["number"],caption=cap["text"])
        for cell in t["cells"]:
            cell["id"] = f'{t["id"]}-r{cell["row"]}c{cell["col"]}'
        headers=[c for c in t["cells"] if c.get("header_candidate") or
                 (t["method"]=="ruled_grid" and c["row"]==1)]
        first_col={c["row"]:c for c in t["cells"] if c["col"]==1}
        for c in t["cells"]:
            c["column_headers"]=[h["id"] for h in headers if h["row"]<c["row"] and
                                 h["col"]<=c["col"]<h["col"]+h["colspan"]]
            if c["col"]>1 and c["row"] in first_col:
                c["row_label"]=first_col[c["row"]]["id"]
        for ln in lines:
            if contains_center(t["box"], ln["box"]):
                ln["role"] = "table_text"
