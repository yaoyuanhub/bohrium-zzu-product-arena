"""Resolve evidence locators to original table cells and physical positions."""
import csv
from io import StringIO
import re

from tex_source import Review, clean, group, normalized, read, sha, within, ws


def one(items, label):
    values = list(items)
    if len(values) != 1:
        raise Review(f"{label}: expected one match, found {len(values)}")
    return values[0]


def anchor_matches(line, anchor):
    return bool(anchor) and (ws(line) == ws(anchor) or ws(line).startswith(ws(anchor)))


def anchored(text, anchor):
    return one(((number, line) for number, line in enumerate(text.splitlines(), 1)
                if anchor_matches(line, anchor)), f"Anchor {anchor!r}")


def csv_records(text, sep):
    if len(sep) != 1:
        raise ValueError("CSV separator must be one character")
    reader = csv.reader(StringIO(text, newline=""), delimiter=sep, strict=True)
    last = 0
    try:
        for values in reader:
            if values:
                yield {"line": last + 1, "end_line": reader.line_num, "cells": values,
                       "spans": [1] * len(values)}
            last = reader.line_num
    except csv.Error as exc:
        raise Review(f"Invalid CSV near line {reader.line_num}: {exc}") from exc


def tex_split(line):
    line = clean(line).strip()
    if re.search(r"\\(?:multirow|omit|span|csname|halign|input|newcommand|def)\b", line):
        raise Review("TeX merge or generated cells require source and printed-page review")
    line = re.sub(r"^\\(?:toprule|midrule|bottomrule|hline)\b\s*", "", line)
    line = re.sub(r"\\\\\s*(?:\[[^\]]*\])?\s*$", "", line)
    depth, index, start = 0, 0, 0
    fields = []
    while index < len(line):
        char = line[index]
        if char == "\\":
            index += 2
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth < 0:
                raise Review("Unbalanced TeX row")
        elif char == "&" and depth == 0:
            fields.append(line[start:index].strip())
            start = index + 1
        index += 1
    if depth:
        raise Review("Wrapped or unbalanced TeX cells require review")
    fields.append(line[start:].strip())
    cells, spans = [], []
    for field in fields:
        if field.startswith(r"\multicolumn"):
            pos = len(r"\multicolumn")
            args = []
            for _ in range(3):
                while pos < len(field) and field[pos].isspace():
                    pos += 1
                if pos == len(field) or field[pos] != "{":
                    raise Review("Cannot resolve multicolumn arguments")
                value, pos = group(field, pos)
                args.append(value)
            if not args[0].isdigit() or not 1 <= int(args[0]) <= 1000 or field[pos:].strip():
                raise Review("Nonliteral multicolumn span")
            count = int(args[0])
            cells.extend([args[2]] * count)
            spans.extend([count] * count)
        else:
            cells.append(field)
            spans.append(1)
    return cells, spans


def tex_records(text, start, end):
    for number, original in enumerate(text.splitlines(), 1):
        if number < start or number > end:
            continue
        line = clean(original).strip()
        if not line or line.startswith((r"\begin", r"\end", r"\caption", r"\label")):
            continue
        if re.fullmatch(r"(?:\\(?:toprule|midrule|bottomrule|hline|cline|cmidrule)(?:\{[^}]*\})?\s*)+", line):
            continue
        if not re.search(r"\\\\\s*(?:\[[^\]]*\])?\s*$", line):
            if "&" in line or r"\multicolumn" in line:
                raise Review(f"Potential multi-line TeX row at {number}")
            continue
        if re.search(r"\\\\.+\\\\", line):
            raise Review(f"Multiple TeX rows on one line at {number}")
        values, spans = tex_split(line)
        yield {"line": number, "end_line": number, "cells": values, "spans": spans}


def physical(row, col):
    if type(col) is not int or not 1 <= col <= len(row["cells"]):
        raise Review(f"Physical column {col} absent at line {row['line']}")
    return row["cells"][col - 1]


def carry(values):
    result, previous = [], ""
    for value in values:
        if value.strip():
            previous = value
        result.append(previous)
    return result


def check_row_keys(row, keys):
    return all(normalized(physical(row, key["column"])) == normalized(str(key["is"])) for key in keys)


def locate(root, locator):
    filename = locator["file"]
    path = within(root, filename)
    text = read(path)
    suffix = path.suffix.lower()
    notes = []
    title = None
    if "grid" in locator:
        spec = locator["grid"]
        start = anchored(text, spec["start"])[0] if spec.get("start") else 1
        end = anchored(text, spec["end"])[0] if spec.get("end") else len(text.splitlines())
        if start > end:
            raise Review("Invalid table boundaries")
        is_tex = suffix in {".tex", ".ltx"}
        if is_tex and not spec.get("start") and len(re.findall(r"\\begin\{(?:tabular\*?|tabularx|longtable)\}", clean(text))) > 1:
            raise Review("Multiple TeX tables need explicit start/end boundaries")
        sep = spec.get("separator", "\t" if suffix == ".tsv" else ",")
        rows = list(tex_records(text, start, end) if is_tex else
                    (r for r in csv_records(text, sep) if start <= r["line"] <= r["end_line"] <= end))
        levels, numbers = [], []
        for header in spec["headers"]:
            number, _ = anchored(text, header["anchor"])
            record = one((r for r in rows if r["line"] == number), "Header record")
            values = record["cells"]
            levels.append(carry(values) if header.get("fill_right") else values)
            numbers.append(number)
        if not levels or numbers != sorted(set(numbers)) or len({len(level) for level in levels}) != 1:
            raise Review("Header rows have incompatible widths or order")
        target_path = list(map(normalized, spec["column_path"]))
        col = one((i for i, names in enumerate(zip(*levels), 1)
                   if list(map(normalized, names)) == target_path), "Full column path")
        chosen = [r for r in rows if r["line"] > max(numbers)]
        if not spec["row_keys"]:
            raise Review("At least one row key must be specified")
        if any(len(r["cells"]) != len(levels[0]) for r in chosen):
            raise Review("Data columns have different width from the selected table header")
        row = one((r for r in chosen if check_row_keys(r, spec["row_keys"])), "Data record")
        if row["spans"][col - 1] != 1:
            raise Review("Selected data cell spans physical columns")
        value = physical(row, col)
        title = [level[col - 1] for level in levels]
        notes = [{"line": n, "text": s} for n, s in
                 (anchored(text, note if isinstance(note, str) else note["anchor"])
                  for note in spec.get("notes", []))]
    else:
        number, line = anchored(text, locator["anchor"])
        col = locator.get("column")
        sep = locator.get("separator", "\t" if suffix == ".tsv" else ",")
        row = {"line": number, "end_line": number}
        if col is not None:
            if suffix in {".tex", ".ltx"} and sep == "&":
                cells, spans = tex_split(line)
                row.update(cells=cells, spans=spans)
            elif suffix in {".csv", ".tsv"} or "separator" in locator:
                row = one((r for r in csv_records(text, sep) if r["line"] == number), "Anchor record")
            else:
                raise Review("Give a separator for a numbered column in plain text")
            value = physical(row, col)
        else:
            value = line
        if "literal" in locator:
            quoted = str(locator["literal"])
            pattern = re.escape(quoted)
            if re.fullmatch(r"[+\-−]?\d+(?:\.\d+)?", quoted):
                pattern = r"(?<![\w.+\-−])" + pattern + r"(?![\w.]|[.,]\d)"
            if len(re.findall(pattern, value)) != 1:
                raise Review(f"Literal requires a unique exact occurrence: {quoted!r}")
            value = quoted
    if not str(value).strip():
        raise Review(f"Blank value in {filename}:{row['line']}")
    return {"file": filename, "sha256": sha(path), "value": value.strip(), "line": row["line"],
            "end_line": row["end_line"], "column": col, "column_path": title, "notes": notes}
