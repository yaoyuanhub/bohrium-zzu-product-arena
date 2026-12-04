"""Attach visual roles, line IDs and physical cell geometry to native PDF text."""
from collections import Counter
from statistics import median
import re

OBJECT_NUMBER=r"(?:[A-Z][.-]?)?\d+(?:[.-]\d+)*[a-z]?|[IVXLCDM]+"
OBJECT_REF = re.compile(r"(?<!\w)(?P<kind>table|tab\.|fig(?:ure)?\.?)\s+(?P<num>(?:"+OBJECT_NUMBER+
                        r"))(?!\w)|(?P<cn>[图表])\s*(?P<cnum>(?:"+OBJECT_NUMBER+r"))",re.I)
PREDICATE = re.compile(r"^\s*(?:shows?|compares?|summari[sz]es?|lists?|presents?|illustrates?|reports?|describes?|depicts?|显示|给出|列出|对比|所示|中|为)\b|^\s*(?:显示|给出|列出|对比|所示|中|为)", re.I)
CONTINUED = re.compile(r"\bcontinued\b|\bcont\.|续", re.I)
FOOTNOTE = re.compile(r"^\s*(?:Note[s]?[:.]|注[:：]|[*†‡])", re.I)


def object_parts(match):
    kind = match["kind"] or match["cn"]
    return ("table" if kind.casefold() in {"table", "tab.", "表"} else "figure",
            (match["num"] or match["cnum"]).upper().replace("-","."))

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
                original = values[r][c] or ""
                if b is None:
                    cells.append(dict(row=r+1, col=c+1, box=None, text="", rowspan=1,
                                      colspan=1, line_ids=[], state="merged"))
                    continue
                clipped = page.get_textbox(b)
                cell = formatted_cell(r+1, c+1, b, clipped.strip() or original, lines,
                    1+sum(b[1]+1 < y < b[3]-1 for y in ys),
                    1+sum(b[0]+1 < x < b[2]-1 for x in xs))
                if " ".join(clipped.split()) != " ".join(original.split()):
                    cell.update(grid_text=original, clip_text=clipped, review=True)
                cells.append(cell)
        narrow = {col for col in range(1, table.col_count + 1) if all(
            cell["box"] and not cell["text"] and cell["box"][2]-cell["box"][0] < 2.25
            for cell in cells if cell["col"] == col)}
        headers = table.header
        if headers and headers.external:
            proposed = [formatted_cell(0,col,b,name,lines) for col,(b,name) in
                        enumerate(zip(headers.cells,headers.names),1) if b and name]
            rejected_roles = {"figure_caption","table_caption","heading","heading_candidate"}
            roof = {line["id"] for line in lines if line["role"] in rejected_roles}
            if len(proposed)>=2 and all(cell["line_ids"] and not roof.intersection(cell["line_ids"]) for cell in proposed):
                cells.extend(dict(cell,header_candidate=True) for cell in proposed)
        tables.append(dict(box=list(table.bbox), method="ruled_grid", cells=cells,
                           narrow_columns=sorted(narrow), column_bounds=xs))
    tables.extend(single_band_grids(page,lines,tables))
    return tables


def single_band_grids(page,lines,existing):
    """Recover one-row ruled grids omitted by some find_tables versions."""
    groups = {}
    segments = []
    for drawing in page.get_drawings():
        for item in drawing["items"]:
            if item[0]=="l":
                segments.append(item[1:3])
            elif item[0]=="re":
                r = item[1]
                segments.extend(((r.tl,r.tr),(r.tr,r.br),(r.br,r.bl),(r.bl,r.tl)))
    vertical = []
    for a,b in segments:
        if abs(a.y-b.y)<.75 and abs(a.x-b.x)>40:
            edge = tuple(round(x,1) for x in sorted((a.x,b.x)))
            groups.setdefault(edge,set()).add(round(a.y,1))
        elif abs(a.x-b.x)<.75 and abs(a.y-b.y)>8:
            vertical.append((a.x,min(a.y,b.y),max(a.y,b.y)))
    candidates = []
    for (left,right), edges in groups.items():
        if len(edges)!=2:
            continue
        top,bottom = sorted(edges)
        if bottom-top>100:
            continue
        box = [left,top,right,bottom]
        if any(contains_center(t["box"],box) for t in existing):
            continue
        xs = sorted({round(x,1) for x,y0,y1 in vertical if left-1<=x<=right+1
                     and abs(y0-top)<2 and abs(y1-bottom)<2})
        if len(xs)<3 or abs(xs[0]-left)>2 or abs(xs[-1]-right)>2:
            continue
        cells = []
        for i,(x0,x1) in enumerate(zip(xs,xs[1:]),1):
            cell = [x0,top,x1,bottom]
            cells.append(formatted_cell(1,i,cell,page.get_textbox(cell).strip(),lines))
        if sum(bool(cell["text"]) for cell in cells)<2:
            continue
        candidates.append(dict(box=box,method="ruled_grid",cells=cells,column_bounds=xs,
                               narrow_columns=[],review=True))
    return candidates


def word_rows(page):
    bands = []
    for word in sorted(page.get_text("words"), key=lambda w: ((w[1]+w[3])/2, w[0])):
        box, text = list(word[:4]), word[4]
        mid = (box[1]+box[3])/2
        if not bands or mid-bands[-1][0] > max(2, (box[3]-box[1])/3):
            bands.append((mid, []))
        bands[-1][1].append((box, text))
    result = []
    for y, words in bands:
        cells = []
        for box, text in sorted(words):
            if cells and box[0]-cells[-1][0][2] <= max(9, .85*(box[3]-box[1])):
                prev_box, prev = cells.pop()
                cells.append((union([prev_box, box]), prev+" "+text))
            else:
                cells.append((box, text))
        result.append((y, cells))
    return result


def shared_table_gaps(first, rows, has_headers, width, is_number):
    """Find separators supported by independently complete rows, retaining the evidence."""
    count = len(first)
    base_x = [box[0] for box,_ in first]
    usable = []
    for y,row in rows:
        if (len(row)==count and row and not FOOTNOTE.match(row[0][1]) and
                any(is_number(text) for _,text in row[1:]) and
                all(abs(pair[0][0]-x)<=max(24,.045*width) for pair,x in zip(row,base_x))):
            usable.append((y,row))
    if len(usable)<2:
        return None
    support = [first,*[row for _,row in usable]] if has_headers else [row for _,row in usable]
    gaps = []
    for col in range(count-1):
        low = max(row[col][0][2] for row in support)
        high = min(row[col+1][0][0] for row in support)
        if high-low<max(6,.012*width):
            return None
        gaps.append([low,high])
    return gaps,usable


def band_tables(page, lines, existing):
    """Recover captioned open tables from recurrent word coordinates and numeric fields."""
    from values import measurement

    captions = [line for line in lines if line["role"]=="table_caption"]
    if not captions:
        return []
    rows, rules = word_rows(page), horizontal_rules(page)
    results = []
    for cap in captions:
        if any(t["box"][0]-35 <= cap["box"][0] <= t["box"][2] and
               abs(cap["box"][3]-t["box"][1]) < 50 for t in existing):
            continue
        nearby = [rule for rule in rules if cap["box"][3]-3 <= rule[1] <= cap["box"][3]+38
                  and rule[0]-24 <= cap["box"][0] < rule[2]]
        rule = min(nearby, key=lambda rule: rule[1]) if nearby else None
        x0 = rule[0]-2 if rule else cap["box"][0]-22
        x1 = rule[2]+2 if rule else page.rect.width
        peers = [peer for peer in captions if peer["box"][0]>cap["box"][0]+30
                 and abs(peer["box"][1]-cap["box"][1])<=10]
        if peers:
            x1 = min(x1,min(peer["box"][0] for peer in peers)-8)
        candidates = [(y, [(box, text) for box, text in row if x0 <= box[0] < x1])
                      for y, row in rows if y > cap["box"][3] and y <= cap["box"][3]+310]
        if not candidates or candidates[0][0]-cap["box"][3] > 38:
            continue
        top, first = candidates[0]
        if not 2 <= len(first) <= 16:
            continue
        def is_number(text):
            return measurement(text)["kind"] not in {"unparsed","blank","missing","not_applicable"}

        has_headers = all(re.search(r"[^\W\d_]", text) and not is_number(text) for _, text in first)
        if not has_headers and (not CONTINUED.search(cap["text"]) or
                                not any(is_number(text) for _, text in first[1:])):
            continue
        starts = [box[0] for box, _ in first]
        sequence = candidates[1:] if has_headers else candidates
        # Stop the evidence scan at the first discontinuity or another caption.
        nearby_rows = []
        prev_y = top
        for y,row in sequence:
            if y-prev_y>(48 if has_headers and not nearby_rows else 34) or not row or FOOTNOTE.match(row[0][1]) or OBJECT_REF.match(row[0][1]):
                break
            nearby_rows.append((y,row))
            prev_y = y
        consensus = shared_table_gaps(first,nearby_rows,has_headers,page.rect.width,is_number)
        if not consensus:
            continue
        gaps,support = consensus
        boundaries = [(lo+hi)/2 for lo,hi in gaps]
        def map_row(row):
            result = {}
            for box, text in row:
                col = sum(box[0] >= boundary for boundary in boundaries) + 1
                if col in result or (col<len(first) and box[2]>boundaries[col-1]+1):
                    return {}
                result[col] = (box, text)
            return result

        cells = [dict(formatted_cell(1, col, box, text, lines), header_candidate=True)
                 for col, (box, text) in enumerate(first, 1)] if has_headers else []
        sequence = nearby_rows
        last_y = top
        if has_headers and sequence:
            units = map_row(sequence[0][1])
            if units and sequence[0][0]-top <= 24 and all(
                    re.fullmatch(r"\([^()]+\)", text) for _,text in units.values()):
                for col, (box, text) in units.items():
                    cell = cells[col-1]
                    cell.update(text=cell["text"]+"\n"+text, box=union([cell["box"],box]),
                                unit_line_ids=[line["id"] for line in lines if contains_center(box,line["box"])])
                    cell["line_ids"] += [key for key in cell["unit_line_ids"] if key not in cell["line_ids"]]
                last_y = sequence[0][0]
                sequence = sequence[1:]
        data, seen_numeric = [], set()
        for y, row in sequence:
            if y-last_y>(48 if has_headers and not data and last_y==top else 34) or not row or FOOTNOTE.match(row[0][1]):
                break
            mapped = map_row(row)
            numeric = {col for col, (_, text) in mapped.items() if col>1 and is_number(text)}
            missing = any(col>1 and measurement(text)["kind"] in {"missing","not_applicable"} for col, (_, text) in mapped.items())
            if 1 not in mapped or (not numeric and not missing):
                break
            if abs(mapped[1][0][0]-starts[0]) > 12:
                break
            data.append(mapped)
            seen_numeric.update(numeric)
            last_y = y
        if len(data) < 2 or not seen_numeric:
            continue
        for row_number, row in enumerate(data, 2 if has_headers else 1):
            for col in range(1, len(first)+1):
                if col in row:
                    box, text = row[col]
                    cells.append(formatted_cell(row_number,col,box,text,lines))
                else:
                    cells.append(dict(row=row_number,col=col,box=None,text="",rowspan=1,colspan=1,
                                      line_ids=[],state="blank"))
        bounds = union([cell["box"] for cell in cells if cell["box"]])
        if any(contains_center(t["box"],bounds) or contains_center(bounds,t["box"]) for t in existing+results):
            continue
        # Compare recurrent left edges of data columns. The outer right edge may
        # move when the last value or unit is longer on the following page.
        guides = [median([row[col][0][0] for row in data if col in row] or [starts[col-1]])
                  for col in range(1,len(first)+1)]
        supported = all(sum(col in row and abs(row[col][0][0]-guides[col-1]) <= 8 for row in data)
                        >= 2 for col in range(1,len(first)+1))
        results.append(dict(box=bounds,cells=cells,method="aligned_words_candidate",caption_id=cap["id"],
                            number=cap["number"],has_header=has_headers,
                            column_bounds=guides,alignment_verified=supported,
                            alignment={"method":"shared gaps in the header and complete data bands",
                                       "gaps":gaps,"support_bands":[y for y,_ in support],
                                       "support_line_ids":[[line["id"] for line in lines if
                                          any(contains_center(box,line["box"]) for box,_ in row)]
                                           for _,row in support]},review=True))
    return results

def tag_lines(lines, page_height=None):
    sizes = [ln["size"] for ln in lines if ln.get("size") and ln.get("box") and
             (not page_height or .075 < (ln["box"][1] + ln["box"][3]) / (2 * page_height) < .92)]
    body = median(sizes) if sizes else 10
    for ln in lines:
        s = ln["text"].strip()
        caption = OBJECT_REF.match(s)
        role = "text"
        if caption and not PREDICATE.match(s[caption.end():]):
            kind, number = object_parts(caption)
            role = kind + "_caption"
            ln["number"] = number
        elif FOOTNOTE.match(s):
            role = "footnote_candidate"
        elif HEADING.match(s) or (len(s)<110 and SECTION.match(s) and (ln.get("bold") or ln.get("size",0)>=body)):
            role = "heading"
        elif re.search(r"[=∑∫√≈≤≥∂∝]",s) or re.match(r"^\(\s*\d+[a-z]?\s*\)$",s):
            role = "formula_candidate"
        elif len(s)<120 and ln.get("size",0)>body*1.22:
            role = "heading_candidate"
        ln["role"] = role
    # TeX commonly emits the section number and heading as two source lines.
    for a,b in zip(lines,lines[1:]):
        number = re.fullmatch(r"\d+(?:\.\d+)*\.?",a["text"].strip())
        if (not number or a["role"]!="text" or b["role"] not in {"text","heading_candidate"}
                or not a.get("bold") or not b.get("bold") or a["block"]!=b["block"]
                or not re.search(r"[^\W\d_]",b["text"]) or len(b["text"])>105):
            continue
        xgap = b["box"][0]-a["box"][2]
        if abs(a["box"][1]-b["box"][1])<=2 and 0<=xgap<=3*a["size"]:
            a.update(role="heading_number", heading_for=b["id"])
            b.update(role="heading", section_number=number[0].rstrip("."),
                     number_source=a["id"], section_box=union([a["box"],b["box"]]))


def decorate_tables(tables, lines, page_id):
    caps = [ln for ln in lines if ln["role"]=="table_caption"]
    for i,t in enumerate(tables,1):
        t["id"] = f"{page_id}-t{i}"
        x0,y0,x1,y1 = t["box"]
        from values import header_cells, logical_rows

        t["ordinal"] = i
        def gap(line):
            return min(abs(line["box"][3]-y0), abs(line["box"][1]-y1))

        nearby = sorted([ln for ln in caps if gap(ln) <= 85 and
                         min(x1, ln["box"][2])-max(x0, ln["box"][0]) >=
                         .35*min(x1-x0, ln["box"][2]-ln["box"][0])], key=gap)
        explicit = next((ln for ln in caps if ln["id"] == t.get("caption_id")), None)
        if explicit or (nearby and (len(nearby)==1 or gap(nearby[1])-gap(nearby[0]) >= 12)):
            cap = explicit or nearby[0]
            t.update(caption_id=cap["id"], number=cap["number"], caption=cap["text"],
                     continuation_marker=bool(CONTINUED.search(cap["text"])))
        elif nearby:
            t["caption_review"] = [{"id": ln["id"], "gap": gap(ln)} for ln in nearby]
        t["footnotes"] = [ln["id"] for ln in lines if ln["role"]=="footnote_candidate"
                          and 0 <= ln["box"][1]-y1 <= 30 and x0-5 <= ln["box"][0] <= x1]
        for cell in t["cells"]:
            cell["id"] = f'{t["id"]}-r{cell["row"]}c{cell["col"]}'
            if cell.get("unit_line_ids"):
                cell["unit_anchor"] = cell["unit_line_ids"][0]
        headers = header_cells(t)
        first_col = {c["row"]: c for c in t["cells"] if c["col"]==1}
        for c in t["cells"]:
            c["column_headers"] = [h["id"] for h in headers if h["row"]<c["row"] and
                                   h["col"]<=c["col"]<h["col"]+h["colspan"]]
            if c["col"]>1 and c["row"] in first_col:
                c["row_label"] = first_col[c["row"]]["id"]
            if c["col"] in t.get("narrow_columns", []):
                c["state"] = "rule_artifact"
        logical_rows(t, lines)
        for ln in lines:
            if ln["role"] not in {"table_caption", "footnote_candidate"} and contains_center(t["box"], ln["box"]):
                ln["role"] = "table_text"
