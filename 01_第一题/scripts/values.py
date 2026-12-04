"""Physical and logical table records, with source-linked measurement fields."""
import csv
import re
import unicodedata
from collections import defaultdict
from statistics import median

from structure import union

MISSING = {"–", "—", "-", "−", "na", "nd", "…"}
NOT_APPLICABLE = {"n/a","not applicable","不适用"}
NUMBER = r"[+\-−]?(?:\d+(?:[.,]\d+)*|\.\d+)(?:[eE][+\-−]?\d+)?"
READING = re.compile(
    rf"(?P<op><=|>=|[<>≤≥~≈∼])?\s*(?P<value>{NUMBER})"
    rf"(?:\s*(?P<sep>±|[–—]|to)\s*(?P<other>{NUMBER}))?"
    r"(?:\s*(?P<unit>[%°µμA-Za-zΩ][%°µμA-Za-zΩ0-9/²³^·\-]*))?"
    r"(?P<mark>[*†‡]+)?$", re.I)
OPERATORS = {"≤": "upper_inclusive", "<=": "upper_inclusive", "<": "upper_exclusive",
             "≥": "lower_inclusive", ">=": "lower_inclusive", ">": "lower_exclusive",
             "~": "approximate", "≈": "approximate", "∼": "approximate"}
UNIT = re.compile(r"\s*[\[(]([^\])]+)[\])]\s*$")


def measurement(text):
    clean = " ".join(text.split())
    if clean.casefold() in NOT_APPLICABLE:
        return {"kind":"not_applicable"}
    match = READING.fullmatch(clean)
    if match is None:
        kind = "blank" if not clean else "missing" if clean.casefold() in MISSING else "unparsed"
        return {"kind": kind}
    parts = {key: value for key, value in match.groupdict().items() if value}
    op, sep = parts.pop("op", None), parts.pop("sep", None)
    kind = OPERATORS[op] if op else {"±": "uncertainty", "–": "range", "—": "range",
                                     "to": "range"}.get(sep.casefold() if sep else None, "value")
    if "other" in parts:
        parts["error" if sep == "±" else "range_end"] = parts.pop("other")
    return {"kind": kind, **parts}


def name_key(text):
    return " ".join(unicodedata.normalize("NFKC", text).casefold().split())


def header_cells(table):
    explicit = [cell for cell in table["cells"] if cell.get("header_candidate")]
    if explicit:
        return explicit
    if table.get("continuation_marker") or table["method"] != "ruled_grid":
        return []
    first = [cell for cell in table["cells"] if cell["row"] == 1 and cell.get("box")]
    if not first or any(measurement(cell["text"])["kind"] not in {"unparsed", "blank"} for cell in first):
        return []
    if not any(cell["colspan"]>1 for cell in first):
        return first
    # A spanning parent plus a full following label row can define leaf
    # headings. Require numeric body rows so words in a text table do not
    # silently become a multi-level header.
    children=[cell for cell in table["cells"] if cell["row"]==2 and cell.get("box")]
    numeric_body=any(cell["row"]>2 and measurement(cell["text"])["kind"] not in
                     {"unparsed","blank","missing","not_applicable"} for cell in table["cells"])
    valid_children=(len(children)>=2 and all(measurement(cell["text"])["kind"] in {"unparsed","blank"}
                                             for cell in children))
    return first+children if valid_children and numeric_body else first


def logical_rows(table, lines):
    if table["method"] != "ruled_grid":
        return
    table["visual_rows"] = []
    table["visual_row_review"] = []
    by_id = {line["id"]: line for line in lines}
    rows = defaultdict(list)
    for cell in table["cells"]:
        if cell.get("box") and cell["colspan"] == cell["rowspan"] == 1:
            rows[cell["row"]].append(cell)
    for row, cells in rows.items():
        cells.sort(key=lambda cell: cell["col"])
        by_cell = [[by_id[key] for key in cell["line_ids"] if
                    by_id[key]["source"] == "native" and by_id[key].get("spans")] for cell in cells]
        labels = by_cell[0]
        if cells[0]["col"] != 1 or len(labels) < 2:
            continue
        numeric = [group for group in by_cell[1:] if group and
                   all(measurement(line["text"])["kind"] not in {"blank", "missing", "not_applicable", "unparsed"}
                       for line in group)]
        if not numeric:
            continue
        if len(numeric) < 2 or len(numeric) != len(cells) - 1 or any(len(group) != len(labels) for group in numeric):
            table["visual_row_review"].append({"row": row, "reason": "unequal label and numeric line groups"})
            continue
        groups = [sorted(group, key=lambda line: line["spans"][0]["baseline"]) for group in by_cell]
        tolerance = max(1, .2 * min(median(line["box"][3] - line["box"][1] for line in group)
                                   for group in groups))
        baselines = [[line["spans"][0]["baseline"] for line in group] for group in groups]
        if (any(b - a <= 2 * tolerance for a, b in zip(baselines[0], baselines[0][1:])) or
                any(max(band) - min(band) > tolerance for band in zip(*baselines))):
            table["visual_row_review"].append({"row": row, "reason": "baseline alignment uncertain",
                                               "baselines": baselines, "tolerance": tolerance})
            continue
        for pos, band in enumerate(zip(*groups), 1):
            logical = []
            for cell, line in zip(cells, band):
                logical.append({**cell, "id": f'{cell["id"]}-v{pos}', "physical_cell_id": cell["id"],
                                "line_ids": [line["id"]], "box": line["box"], "text": line["text"],
                                "display_text": line.get("display_text", line["text"])})
            for cell in logical[1:]:
                cell["row_label"] = logical[0]["id"]
            table["visual_rows"].append({"row": row, "position": pos, "cells": logical,
                                         "box": union([line["box"] for line in band]),
                                         "baselines": [line["spans"][0]["baseline"] for line in band]})


def all_cells(table):
    yield from table["cells"]
    for row in table.get("visual_rows", []):
        yield from row["cells"]


def enrich(pages, source):
    cells_by_id = {cell["id"]: cell for page in pages for table in page["tables"] for cell in all_cells(table)}
    lines_by_id = {line["id"]: line for page in pages for line in page["lines"]}
    anchor_pages = {line["id"]:page["page"] for page in pages for line in page["lines"]}
    anchor_pages.update({cell["id"]:page["page"] for page in pages for table in page["tables"]
                         for cell in all_cells(table)})
    def location(key):
        anchor = cells_by_id.get(key) or lines_by_id.get(key)
        if anchor:
            return {"id":key,"file":source,"physical_page":anchor_pages[key],"box":anchor.get("box")}
        return None
    for page in pages:
        for table in page["tables"]:
            heading_ids = {head["id"] for head in header_cells(table)}
            for cell in all_cells(table):
                if cell.get("physical_cell_id"):
                    cell["column_headers"] = cells_by_id[cell["physical_cell_id"]]["column_headers"]
                label = cells_by_id.get(cell.get("row_label"), {})
                heads = [cells_by_id[key] for key in cell.get("column_headers", []) if key in cells_by_id]
                source_lines=[lines_by_id[key] for key in cell["line_ids"] if key in lines_by_id]
                raw_from_lines=" ".join(line["text"] for line in source_lines)
                shown_from_lines="\n".join(line.get("display_text",line["text"]) for line in source_lines)
                if (" ".join(raw_from_lines.split())==" ".join(cell["text"].split()) and
                        any(line.get("display_text",line["text"])!=line["text"] for line in source_lines)):
                    cell["display_text"]=shown_from_lines
                    cell["display_evidence"]=[line["id"] for line in source_lines if "display_text" in line]
                reading = measurement(cell["text"])
                explicit = reading.get("unit")
                units = [{"text": match[1], "id": head.get("unit_anchor", head["id"])}
                         for head in heads if (match := UNIT.search(head["text"]))]
                if explicit:
                    units.insert(0, {"text": explicit, "id": cell["id"]})
                for unit in units:
                    unit.update(location(unit["id"]) or {})
                if units:
                    reading["unit"] = units[0]["text"]
                notes = [lines_by_id[key]["id"] for key in table.get("footnotes", [])
                         if key in lines_by_id and reading.get("mark") and
                         lines_by_id[key]["text"].strip().startswith(reading["mark"])]
                cell.update(file=source, physical_page=page["page"], table=table["ordinal"],
                            table_number=table.get("number"), column=cell["col"], printed=cell["text"],
                            row_label_text=label.get("text"), heading=" / ".join(head["text"] for head in heads),
                            heading_anchor=heads[-1]["id"] if heads else None, measurement=reading,
                            value_source=location(cell["id"]), row_source=location(cell.get("row_label")),
                            header_sources=[location(head["id"]) for head in heads],
                            unit_sources=units, unit_conflict=len({unicodedata.normalize("NFKC",item["text"]) for item in units}) > 1,
                            footnotes=notes,footnote_sources=[location(key) for key in notes],
                            is_header=cell["id"] in heading_ids)
                if not cell["box"] or cell.get("state")=="rule_artifact":
                    cell["measurement"] = {"kind": cell.get("state", "unaligned"), **(
                        {"unit":reading["unit"]} if "unit" in reading else {})}


def query(pages, row, column, number=None, table=None, printed_number=None):
    matches = []
    for page in pages:
        if number is not None and page["page"] != number:
            continue
        for group in page["tables"]:
            if table is not None and group["ordinal"] != table:
                continue
            if printed_number is not None and name_key(group.get("number") or "")!=name_key(printed_number):
                continue
            for cell in all_cells(group):
                heading = cell.get("heading", "")
                leaf = heading.rsplit(" / ", 1)[-1]
                if not cell.get("is_header") and cell.get("state")!="rule_artifact" and name_key(cell.get("row_label_text") or "") == name_key(row) and \
                        name_key(column) in {name_key(heading), name_key(leaf), name_key(UNIT.sub("", leaf))}:
                    matches.append(cell)
    status = "ambiguous" if len(matches) > 1 else "not_found"
    if len(matches) == 1:
        kind = matches[0]["measurement"]["kind"]
        status = kind if kind in {"blank", "merged", "unaligned"} else "value"
    return {"status": status, "candidates": matches}


def write_tsv(path, pages):
    columns = ("file", "physical_page", "table", "table_number", "row", "column", "row_label_text",
               "heading", "printed", "display_text", "box", "id", "heading_anchor", "footnotes",
               "kind", "value", "error", "range_end", "unit")
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, columns, extrasaction="ignore", delimiter="\t")
        writer.writeheader()
        for page in pages:
            for table in page["tables"]:
                for cell in all_cells(table):
                    writer.writerow({**cell, **cell["measurement"]})
