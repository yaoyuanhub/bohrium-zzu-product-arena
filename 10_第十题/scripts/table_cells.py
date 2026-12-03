"""Resolve a cell using table boundaries, full column ancestry and explicit row keys."""
import csv
import io
import re

from tex_source import compact, group, visible


def tex_row(line):
    line = re.sub(r"\\\\(?:\s*\[[^\]]*\])?\s*$", "", line.strip())
    # Braced ampersands in macros do not delimit a cell.
    spans, depth, start, i = [], 0, 0, 0
    while i < len(line):
        ch = line[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
        elif ch == "&" and depth == 0:
            spans.append(line[start:i])
            start = i + 1
        i += 1
    if depth != 0:
        raise ValueError("Multiline/unbalanced TeX cell; read the source table")
    spans.append(line[start:])
    cells = []
    for span in spans:
        value = compact(span)
        if r"\multirow" in value:
            raise ValueError("Vertical span requires source-grid review")
        if value.startswith(r"\multicolumn"):
            count, pos = group(value, len(r"\multicolumn"))
            _, pos = group(value, pos)
            content, pos = group(value, pos)
            if not count or not count.isdecimal() or not 1 <= int(count) <= 512 or content is None or value[pos:].strip():
                raise ValueError("Unsupported multicolumn cell")
            cells.extend([compact(content)] * int(count))
        else:
            cells.append(value)
    return cells


def unique_hit(lines, cue, label):
    if not isinstance(cue, str) or not cue.strip():
        raise ValueError("Missing anchor for " + label)
    hits = [n for n, s in enumerate(lines) if cue in s]
    if len(hits) != 1:
        raise ValueError("{} anchor {!r} matched {} rows".format(label, cue, len(hits)))
    return hits[0]


def locate_grid(lines, spec):
    first, end = 0, len(lines)
    if "start" in spec:
        first = unique_hit(lines, spec["start"], "table start")
    if "end" in spec:
        end = first + 1 + unique_hit(lines[first+1:], spec["end"], "table end")
    lines = lines[first:end]
    for cue in spec.get("notes", []):
        unique_hit(lines, cue, "unit/footnote")
    sep = spec.get("separator", ",")
    if sep == "&":
        active = visible("\n".join(lines)).split("\n")
        rows = [(i + first + 1, line, None) for i, line in enumerate(active)]
    else:
        reader = csv.reader(io.StringIO("\n".join(lines)), delimiter=sep, strict=True)
        rows, start = [], 0
        for cells in reader:
            rows.append((first + start + 1, "\n".join(lines[start:reader.line_num]),
                         [compact(c) for c in cells]))
            start = reader.line_num
    def cells(row):
        return tex_row(row[1]) if row[2] is None else row[2]
    levels = []
    last = -1
    for header in spec["headers"]:
        idx = unique_hit([r[1] for r in rows], header["anchor"], "column header")
        if idx <= last:
            raise ValueError("Headers must follow their physical order")
        values = cells(rows[idx])
        if header.get("fill_right"):
            previous = ""
            for j, value in enumerate(values):
                if value:
                    previous = value
                else:
                    values[j] = previous
        levels.append(values)
        last = idx
    path = spec["column_path"]
    if not levels or len(path) != len(levels) or len({len(level) for level in levels}) != 1:
        raise ValueError("Header shape differs from requested column path")
    cols = [j for j in range(len(levels[0])) if [level[j] for level in levels] == path]
    if len(cols) != 1:
        raise ValueError("Column path {!r} matched {} columns".format(path, len(cols)))
    keys = spec["row_keys"]
    if not isinstance(keys, list) or not keys or not all(type(k["column"]) is int and
            0 < k["column"] <= len(levels[0]) and isinstance(k["is"], str) for k in keys):
        raise ValueError("Provide explicit row identity columns and values")
    matches = []
    for row in rows[last+1:]:
        if sep == "&" and "&" not in row[1]:
            continue
        vals = cells(row)
        if all(k["column"] <= len(vals) and vals[k["column"]-1] == k["is"] for k in keys):
            if len(vals) != len(levels[0]):
                raise ValueError("Matched row width differs from header")
            matches.append((row[0], vals[cols[0]]))
    if len(matches) != 1:
        raise ValueError("Row identity {!r} matched {} rows".format(keys, len(matches)))
    line, value = matches[0]
    return {"line": line, "column": cols[0]+1, "column_path": path, "row_keys": keys,
            "notes": spec.get("notes", []), "value": value}
