"""Physical table reconstruction, compatibility TSV and exact cell lookup."""
import argparse
from collections import defaultdict
import csv
import json
from pathlib import Path
import re
from statistics import median

from compat_io import atomic_text
from contract import read
from structure import union, word_rows
from values import name_key, measurement as enhanced_measurement

CAPTION = re.compile(r"^(?:table|tab\.|表)\s*(?:[a-z]?\d+[a-z]?|[ivxl]+|[一二三四五六七八九十]+)(?=\W|$)", re.I)
NOTE = re.compile(r"^\s*(?:notes?\s*[:.]|注[：:]|[*†‡]\s*\w|source\s*:)", re.I)
CONTINUED = re.compile(r"\b(?:continued|cont\.|cont[’']d)\b|\bcont\.|续表|接上表|[（(]续[）)]", re.I)
UNIT = re.compile(r"\s*[\[(]([^()\[\]]+)[\])]\s*$")
NUMBER = r"[+−–-]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[eE][+−-]?\d+)?"
UNITS = r"%|‰|°C|mm|cm|km|ms|s|mV|V|Pa|kPa|Hz"
PRINTED_VALUE = re.compile(
    rf"(?:[<>≤≥~≈]?\s*{NUMBER}(?:\s*(?:±|\+/-|–|to)\s*{NUMBER})?"
    rf"(?:\s*\(\s*{NUMBER}(?:\s*[,–-]\s*{NUMBER})?\s*\))?"
    rf"(?:\s*(?:{UNITS}))?[*†‡]*|[—–-]|n/?a|nd)", re.I)
READOUT = re.compile(rf"(?P<op><=|>=|[<>≤≥~≈])?\s*(?P<value>{NUMBER})"
                     rf"(?:\s*(?:±|\+/-)\s*(?P<error>{NUMBER}))?\s*(?P<unit>{UNITS})?")
TSV_COLUMNS = ("page", "table", "row", "column", "row_label", "heading", "value", "bbox",
               "footnotes", "measurement_kind", "measurement_value", "uncertainty", "unit")


def normalized_cells(row):
    return [" ".join(str(v or "").split()) for v in row]


def located_lines(lines, box):
    if not box:
        return []
    return sorted((ln for ln in lines
                   if box[0] <= (ln["bbox"][0] + ln["bbox"][2])/2 < box[2]
                   and box[1] <= (ln["bbox"][1] + ln["bbox"][3])/2 < box[3]),
                  key=lambda ln: (ln["bbox"][1], ln["bbox"][0]))


def aligned_readings(values, boxes, lines, header_boxes, outside):
    labels = (values[0] or "").splitlines()
    label_lines = located_lines(lines, boxes[0])
    if (len(labels) < 2 or labels != [r["text"].strip() for r in label_lines] or
            any(not any(c.isalpha() for c in name) for name in labels)):
        return None
    tolerance = max(1, min(r["bbox"][3]-r["bbox"][1] for r in label_lines)*.2)
    baseline = lambda record: record["spans"][0]["baseline"]
    if any(baseline(b)-baseline(a) <= 2*tolerance for a,b in zip(label_lines,label_lines[1:])):
        return None
    columns, groups = [], []
    for index, (value, box) in enumerate(zip(values, boxes)):
        if not index:
            continue
        parts = (value or "").splitlines()
        numeric = len(parts) == len(labels) and all(re.fullmatch(rf"{NUMBER}%?", p.strip()) for p in parts)
        if not numeric:
            continue
        group = located_lines(lines, box)
        if [r["text"].strip() for r in group] != parts:
            continue
        if any(abs(baseline(a)-baseline(b)) > tolerance for a,b in zip(label_lines, group)):
            continue
        heading_source = located_lines(lines, header_boxes[index]) if index < len(header_boxes) else []
        names = outside.get("names", ())
        heading = names[index] if index < len(names) else heading_source[-1]["text"].strip() if heading_source else None
        columns.append({"column": index + 1, "heading": heading})
        groups.append(group)
    if len(groups) < 2:
        return None
    return {"columns": columns, "records": [
        {"label": label["text"].strip(), "values": [r["text"].strip() for r in step],
         "bbox": union([r["bbox"] for r in (label, *step)])}
        for label, step in zip(label_lines, zip(*groups))]}


def native_grid(page, table, lines):
    library = table.extract()
    rows, boxes, alternatives, decorations = [], [], [], []
    for ri, row in enumerate(table.rows):
        values, coords = [], []
        for ci, cell in enumerate(row.cells):
            coords.append(list(cell) if cell else None)
            if cell is None:
                values.append(None)
                continue
            raw = library[ri][ci] if ri < len(library) and ci < len(library[ri]) else None
            crop = page.get_textbox(cell).strip()
            value = crop or raw
            if crop and raw is not None and raw != crop:
                alternatives.append({"row": ri+1, "column": ci+1, "raw": raw, "box_text": crop, "bbox": list(cell)})
            if value:
                translations = defaultdict(set)
                for record in located_lines(lines, cell):
                    original = record["text"].strip()
                    translations[original].add(record.get("display_text", original).strip())
                printed = "\n".join(next(iter(translations[p.strip()]))
                                    if len(translations[p.strip()]) == 1 else p for p in value.splitlines())
                if any("display_text" in r for r in located_lines(lines, cell)) and printed != value:
                    decorations.append({"row": ri+1, "column": ci+1, "raw": value, "display": printed})
                    value = printed
            values.append(value)
        boxes.append(coords)
        rows.append(values)
    item = {"bbox": list(table.bbox), "rows": rows, "row_cells": boxes,
            "cells": [list(cell) if cell else None for cell in table.cells],
            "alternate_extractions": alternatives}
    width = max(map(len, rows), default=0)
    keep = []
    for ci in range(width):
        blanks = all(ci >= len(row) or row[ci] in (None, "") for row in rows)
        narrow = all(ci < len(row) and row[ci] and 0 < row[ci][2]-row[ci][0] <= 2.25 for row in boxes)
        if not (blanks and narrow):
            keep.append(ci+1)
    if 0 < len(keep) < width:
        item["reading_columns"] = keep
    if decorations:
        item["formatted_cells"] = decorations
    outside = {}
    header = getattr(table, "header", None)
    if header is not None and header.external:
        outside = {"names": list(header.names), "bbox": list(header.bbox),
                   "cells": [list(box) if box else None for box in header.cells]}
        item["external_header"] = outside
    aligned = []
    for index, (values, cells) in enumerate(zip(rows, boxes), 1):
        if index == 1 and not outside:
            continue
        if values and (record := aligned_readings(values, cells, lines, boxes[0], outside)):
            aligned.append({"grid_row": index, **record})
    if aligned:
        item["aligned_measurements"] = aligned
    return item


def content_for(band):
    return " ".join(value for _, value in band)


def assign(band, separators):
    row = [(None, None) for _ in range(len(separators)+1)]
    for box, text in band:
        if any(box[0] + 1 < cut < box[2] - 1 for cut in separators):
            return None
        index = sum((box[0]+box[2])/2 >= cut for cut in separators)
        if row[index][0]:
            return None
        row[index] = (box, text)
    return row


def unit_label(text):
    return UNIT.fullmatch(text.strip()) and re.fullmatch(r"[\[(][\w°%‰µμ·/⁻⁺^ .−-]{1,24}[\])]", text)


def read_open_grid(bands, pos):
    baseline, caption = bands[pos]
    title = content_for(caption)
    if not CAPTION.match(title) or pos+3 >= len(bands):
        return None
    y, headings = bands[pos+1]
    if not 2 <= len(headings) <= 16 or any(not re.search(r"[^\W\d_]", t) for _,t in headings):
        return None
    font_height = median(box[3]-box[1] for box,_ in headings)
    if y-baseline > max(38, 3.2*font_height):
        return None
    index = pos+2
    next_y, words = bands[index]
    if next_y-y <= 1.75*font_height and all(unit_label(v) for _,v in words):
        cuts = [(a[0][2]+b[0][0])/2 for a,b in zip(headings,headings[1:])]
        units = assign(words, cuts)
        if units:
            headings = [(union([a,b]), name + " " + unit) if b else (a, name)
                        for (a,name),(b,unit) in zip(headings,units)]
            index += 1
            y = next_y
    data, notes = [], []
    for row_y, row in bands[index:]:
        text = content_for(row)
        if row_y-y > max(27, 2.15*font_height) or CAPTION.match(text):
            break
        if NOTE.match(text):
            notes.append({"text": text, "bbox": union([box for box,_ in row])})
        elif notes or not 2 <= len(row) <= len(headings) or not any(PRINTED_VALUE.fullmatch(v) for _,v in row[1:]):
            break
        else:
            data.append(row)
        y = row_y
    complete = [r for r in data if len(r) == len(headings)]
    if len(data) < 2 or not complete:
        return None
    full = [headings, *complete]
    cuts = []
    for col in range(len(headings)-1):
        left = max(row[col][0][2] for row in full)
        right = min(row[col+1][0][0] for row in full)
        if right-left < max(4,.4*font_height):
            return None
        cuts.append((left+right)/2)
    placed = [assign(r, cuts) for r in data]
    if any(not row or not row[0][0] for row in placed):
        return None
    rows = [headings, *placed]
    boxes = [[box for box,_ in row] for row in rows]
    cells = [box for row in boxes for box in row if box]
    return {"bbox": union(cells), "rows": [[v for _,v in row] for row in rows], "row_cells": boxes,
            "cells": cells, "method": "caption and aligned text", "caption": title, "footnotes": notes}


def extract_tables(page, lines):
    tables = []
    try:
        for table in page.find_tables().tables:
            tables.append(native_grid(page, table, lines))
    except (ValueError, RuntimeError, AttributeError) as error:
        tables.append({"unresolved": str(error)})
    bands = word_rows(page)
    for index in range(len(bands)):
        item = read_open_grid(bands, index)
        if item is None:
            continue
        box = item["bbox"]
        x, y = (box[0]+box[2])/2, (box[1]+box[3])/2
        covered = [t for t in tables if "bbox" in t and t["bbox"][0]-2 <= x <= t["bbox"][2]+2
                   and t["bbox"][1]-2 <= y <= t["bbox"][3]+2]
        if not covered:
            tables.append(item)
        for table in covered:
            raw = [normalized_cells(row) for row in table["rows"]]
            new = [[str(v or "").strip() for v in r] for r in item["rows"]]
            if raw == new:
                table.update(caption=item["caption"], footnotes=item["footnotes"], text_cells=item["row_cells"])
            elif raw and raw[0] == new[0] and not table.get("external_header"):
                notes = {n["text"] for n in item["footnotes"]}
                data_rows = []
                for row in raw[1:]:
                    filled = [v for v in row if v]
                    if filled and (all(unit_label(v) for v in filled) or (len(filled) == 1 and filled[0] in notes)):
                        continue
                    data_rows.append(row)
                if data_rows == new[1:]:
                    original = dict(table)
                    table.clear()
                    table.update(item, detected_grid=original, rows=new, text_cells=item["row_cells"],
                                 method="aligned text and PDF grid")
    return tables


def region_for(page, label, kind):
    width, height = page["size"]
    boxes = page["images"] if kind == "figure" else [t["bbox"] for t in page["tables"] if "bbox" in t]
    candidates = []
    for i, box in enumerate(boxes, 1):
        a, b, c, d = box
        if (c-a)*(d-b) > .88*width*height:
            continue
        overlap = min(label[2],c) - max(label[0],a)
        if overlap < .35 * min(max(1,label[2]-label[0]), max(1,c-a)):
            continue
        gap = max(0, label[1]-d, b-label[3])
        if gap <= min(85, .13*height):
            candidates.append({"page": page["page"], "index": i, "bbox": box, "distance_pt": round(gap, 2)})
    candidates.sort(key=lambda candidate: candidate["distance_pt"])
    unique = candidates and (len(candidates) == 1 or candidates[1]["distance_pt"]-candidates[0]["distance_pt"] >= 12)
    return {"matched": candidates[0] if unique else None, "candidates": candidates, "basis": "caption geometry"}


def logical_columns(table, count):
    return [index-1 for index in table.get("reading_columns", range(1, count+1))]


def selected(row, columns):
    return [row[i] if i < len(row) else None for i in columns]


def inherited_compatible(series, table, cols, widths):
    if len(series["header"]) != len(cols) or not series["data"]:
        return False
    last = series["data"][-1]
    current = next((selected(row, cols) for row in table["row_cells"] if all(selected(row, cols))), [])
    previous = last["cells"]
    if len(previous) != len(current) or not all(previous) or not current:
        return False
    before, after = widths
    for i, (a, b) in enumerate(zip(previous, current)):
        coords = (0,) if i == len(cols)-1 else (0,2)
        if any(abs(a[k]/before-b[k]/after) > .029 for k in coords):
            return False
    numbers = [i for i,v in enumerate(last["values"]) if v and PRINTED_VALUE.fullmatch(str(v).strip())]
    first = selected(table["rows"][0], cols)
    return bool(numbers) and all(PRINTED_VALUE.fullmatch(str(first[i] or "").strip()) for i in numbers)


def table_series(pages, objects):
    by_page = {p["page"]: p for p in pages}
    linked = []
    for obj in objects:
        if obj["kind"] != "table":
            continue
        series = None
        for cap in sorted(obj["captions"], key=lambda c:(c["page"], c["bbox"][1])):
            match = cap["regions"]["matched"]
            if not match:
                continue
            page = by_page[cap["page"]]
            number, index = page["page"], match["index"]
            table = [t for t in page["tables"] if "bbox" in t][index-1]
            records = table.get("rows", ())
            if not records or not records[0]:
                continue
            outside = table.get("external_header", {})
            columns = logical_columns(table, len(records[0]))
            header = selected(outside.get("names") or records[0], columns)
            continued = bool(CONTINUED.search(cap["text"]))
            inherited = False
            if continued:
                if not series or number != series["segments"][-1]["page"] + 1:
                    series = None
                    continue
                header_key = [name_key(v) for v in normalized_cells(header)]
                previous = [name_key(v) for v in normalized_cells(series["header"])]
                if header_key != previous and (not outside or CONTINUED.search(" ".join(normalized_cells(outside["names"])))):
                    widths = by_page[number-1]["size"][0], page["size"][0]
                    inherited = inherited_compatible(series, table, columns, widths)
                if not any(header_key) or (header_key != previous and not inherited):
                    series = None
                    continue
            else:
                series = {"number": obj["number"], "header": header, "segments": [], "data": []}
            basis = "previous page, matched numeric cells" if inherited else "on current page"
            series["segments"].append({"page": number, "table": index, "caption": cap["line"],
                                       "bbox": match["bbox"], "header_source": basis})
            start = 0 if outside or inherited else 1
            for j, row in enumerate(records[start:], start):
                boxes = table.get("row_cells", ())
                series["data"].append({"page": number, "table": index, "row": j+1,
                                       "values": selected(row, columns), "physical_columns": [c+1 for c in columns],
                                       "cells": selected(boxes[j], columns) if j < len(boxes) else []})
            if len(series["segments"]) == 2:
                linked.append(series)
    return linked


def measurement(value, heading):
    raw = str(value or "").strip()
    suffix = UNIT.search(str(heading or ""))
    unit = suffix[1] if suffix else None
    match = READOUT.fullmatch(raw)
    if match is None:
        return {"kind": "text" if raw else "blank", "value": None, "uncertainty": None, "unit": unit}
    reading = enhanced_measurement(raw.replace("+/-", "±").replace("‰", "%"))
    kind = "plus_minus" if reading["kind"] == "uncertainty" else reading["kind"]
    # The printed grammar also permits an en dash for a negative sign.
    if kind == "unparsed":
        kind = {"<": "upper_exclusive", "<=": "upper_inclusive", "≤": "upper_inclusive",
                ">": "lower_exclusive", ">=": "lower_inclusive", "≥": "lower_inclusive",
                "~": "approximate", "≈": "approximate"}.get(match["op"], "plus_minus" if match["error"] else "value")
    return {"kind": kind, "value": match["value"], "uncertainty": match["error"], "unit": match["unit"] or unit}


def observations(layout):
    for page in layout["pages"]:
        for index, table in enumerate(page["tables"], 1):
            rows = table.get("rows", ())
            if not rows:
                continue
            outside = table.get("external_header", {})
            headings = outside.get("names") or rows[0]
            columns = logical_columns(table, len(headings))
            boxes = table.get("text_cells") or table.get("row_cells", ())
            note = " | ".join(n["text"] for n in table.get("footnotes", ()))
            offset = 0 if outside else 1
            for ri, values in enumerate(rows[offset:], offset):
                row_label = selected(values, columns[:1])
                for col in columns:
                    heading = (headings[col] if col < len(headings) else None) or ""
                    value = (values[col] if col < len(values) else None) or ""
                    box = boxes[ri][col] if ri < len(boxes) and col < len(boxes[ri]) else None
                    yield (page["page"], index, ri+1, col+1, (row_label[0] or "") if row_label else "",
                           heading, value, box, note, measurement(value, heading))


def write_table_index(path, layout):
    with atomic_text(path) as stream:
        writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
        writer.writerow(TSV_COLUMNS)
        for *where, box, foot, reading in observations(layout):
            writer.writerow((*where, ",".join(f"{v:.2f}" for v in box) if box else "",
                             foot, reading["kind"], reading["value"], reading["uncertainty"], reading["unit"]))


def find_cell(layout, row, heading, page=None, table=None):
    found = []
    for p,t,r,c,label,title,value,box,notes,info in observations(layout):
        if not ((page is None or p == page) and (table is None or t == table)):
            continue
        if name_key(row) != name_key(label) or name_key(heading) not in (name_key(title), name_key(UNIT.sub("",title))):
            continue
        found.append({"page": p, "table": t, "row": r, "column": c, "row_label": label,
                      "heading": title, "printed": value, "measurement": info,
                      "bbox": [float(f"{n:.2f}") for n in box] if box else None, "footnotes": notes,
                      "anchor": f"p{p}:t{t}:r{r}:c{c}" if box else None})
    state = "not_found" if not found else "ambiguous" if len(found) > 1 else "value" if found[0]["printed"] else "blank"
    return {"file": layout.get("file"), "sha256": layout.get("source_sha256"), "state": state, "cells": found}


def main():
    cli = argparse.ArgumentParser(description="Look up a printed table cell by row and column.")
    cli.add_argument("layout", type=Path)
    cli.add_argument("--row", required=True)
    cli.add_argument("--column", required=True)
    cli.add_argument("--page", type=int)
    cli.add_argument("--table", type=int)
    args = cli.parse_args()
    answer = find_cell(read(args.layout), args.row, args.column, args.page, args.table)
    print(json.dumps(answer, ensure_ascii=False, indent=2))
    return 0 if answer["state"] in {"value","blank"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
