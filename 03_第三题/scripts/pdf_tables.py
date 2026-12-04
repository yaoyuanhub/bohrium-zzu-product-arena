"""Coordinate-based table readback and cautious cell binding."""
from collections import Counter
import re

from paper_sources import piece, table_text
from source_index import norm


TABLE_CAPTION = re.compile(r"^Table\s+([0-9]+[A-Za-z]?)(?=\s|[.:]|$)", re.I)
NUMBER = re.compile(r"^[+\-−–<>≤≥]?\s*(?:\d+(?:[.,]\d+)*|\.\d+)(?:[%‰*†‡]|(?:[dhms]\d*)+)*$")
SAMPLE = re.compile(r"\(\s*[Nn]\s*=\s*([\d,\s]+)\s*\)")


def transform(page, box):
    import fitz
    return list(fitz.Rect(box) * page.rotation_matrix)


def xy(words):
    return [min(w[0] for w in words), min(w[1] for w in words), max(w[2] for w in words), max(w[3] for w in words)]


def line_words(words):
    rows = []
    for word in sorted(words, key=lambda w: ((w[1]+w[3])/2, w[0])):
        y = (word[1]+word[3])/2
        if rows and y - rows[-1][0] <= 3.4:
            rows[-1][1].append(word)
        else:
            rows.append((y, [word]))
    return [(y, sorted(cells, key=lambda w: w[0])) for y, cells in rows]


def text_of(words):
    return " ".join(w[4] for w in words)


def comparison(text):
    return norm(text).replace("−", "-").replace("–", "-")


def is_value(word):
    return bool(NUMBER.fullmatch(word[4]))


def reread_grid(page, table):
    """Save both detector output and actual text clipped to each detected cell."""
    rows = [[v or "" for v in row] for row in table.extract()]
    samples = []
    for i, row in enumerate(table.rows):
        line = []
        for j, cell in enumerate(row.cells):
            if cell is None:
                line.append(None)
                continue
            detected = rows[i][j] if i < len(rows) and j < len(rows[i]) else ""
            source = page.get_text("text", clip=cell).strip()
            status = "exact" if comparison(detected) == comparison(source) else "mismatch"
            line.append({"bbox": transform(page, cell), "detected": detected, "native": source, "status": status})
        samples.append(line)
    return rows, samples


def find_captions(page):
    results = []
    for block in page.get_text("blocks"):
        if block[6] != 0:
            continue
        text = block[4].strip()
        match = TABLE_CAPTION.match(text)
        if not match:
            continue
        suffix = text[match.end():].lstrip()
        if not suffix or suffix.startswith((".", ":", "—", "–")) or re.match(r"^\(?cont(?:inued)?\b", suffix, re.I):
            results.append({"label": "Table " + match[1], "text": text, "bbox": list(block[:4])})
    return results


def associates(box, caption):
    other = caption["bbox"]
    common = min(box[2], other[2]) - max(box[0], other[0])
    distance = min(abs(other[3] - box[1]), abs(other[1] - box[3]))
    return common > 30 and distance < 50


def group_headers(headers):
    for i, (_, words) in enumerate(headers):
        markers = [(w[0], SAMPLE.search(w[4])) for w in words if SAMPLE.search(w[4])]
        if not markers or i == 0:
            continue
        prior = headers[i-1][1]
        found = []
        for j, (x, match) in enumerate(markers):
            end = markers[j+1][0] - 9 if j + 1 < len(markers) else float("inf")
            name = text_of(w for w in prior if x - 9 <= w[0] < end)
            if name:
                found.append((x, name, int(re.sub(r"\D", "", match[1]))))
        if found:
            return found, i
    return [], None


def unit(column, caption):
    if re.search(r"(?:\[%\]|\(%\)|\bpercent(?:age)?\b)", column + " " + caption, re.I):
        return "%"
    m = re.search(r"\((Acc|F1|ms|s|kg|m/s|mm|°C|K)\)|\[([^\]]{1,14})\]", column, re.I)
    return next((part for part in m.groups() if part), "") if m else ""


def coordinate_cells(page, box, caption):
    """Infer numeric columns from repeated y/x positions, then read each cell region."""
    rows = line_words(page.get_text("words", clip=box))
    floor = box[0] + (box[2] - box[0]) * .16
    profiles = [(i, [w for w in words if w[0] > floor and is_value(w)])
                for i, (_, words) in enumerate(rows)]
    dense = [(i, vals) for i, vals in profiles if len(vals) >= 3 and
             any(w[0] < vals[0][0] and not is_value(w) for w in rows[i][1])]
    if len(dense) < 2:
        return [], []
    # Repeated row width is more reliable than maximizing the number of tokens
    # in a row, which can include a hyperparameter in the row label.
    counts = Counter(len(vals) for _, vals in dense)
    sample_header = any(SAMPLE.search(text_of(words)) for _, words in rows[:7])
    repeated = [n for n, amount in counts.items() if amount >= 2]
    if not repeated:
        return [], []
    width = max(repeated) if sample_header else max(repeated, key=lambda n: (counts[n], n))
    seeds = [(i, vals) for i, vals in dense if len(vals) == width]
    if len(seeds) < 2:
        return [], []
    anchor = seeds[-1]
    axes = [(w[0]+w[2])/2 for w in anchor[1]]
    aligned = [i for i, vals in seeds if max(abs((v[0]+v[2])/2-x) for v,x in zip(vals, axes)) < 13]
    if len(aligned) < 2:
        return [], []
    # Drop other dense runs separated by prose or an intervening caption.
    dense_first, dense_last = aligned[-1], aligned[-1]
    for i in reversed(aligned[:-1]):
        if rows[dense_first][0] - rows[i][0] > 32:
            break
        dense_first = i
    if dense_first == dense_last:
        return [], []
    headers = rows[max(0, dense_first-4):dense_first]
    headers = [(y, w) for y, w in headers if rows[dense_first][0] - y < 57 and
               not TABLE_CAPTION.match(text_of(w))]
    if not headers:
        return [], []
    groups, group_at = group_headers(headers)
    broad = next((text_of(w) for _, w in headers if re.fullmatch(
        r"(?:Dev|Test|Validation|Training)\s*\.?\s+Set", text_of(w), re.I)), "")
    cut_at = next((i for i in range(len(headers)-1, -1, -1)
                   if re.match(r"^(?:model|system|tasks?|methods?|datasets?|groups?|variable)\b",
                               text_of(headers[i][1]), re.I)), None)
    gap = min(axes[i+1]-axes[i] for i in range(len(axes)-1))
    if gap < 8:
        return [], []
    cuts = [axes[0] - gap*.52, *((a+b)/2 for a,b in zip(axes, axes[1:])), min(box[2], axes[-1]+gap*.7)]
    names = []
    for j, x in enumerate(axes):
        fields = []
        chosen = headers[group_at+1:] if group_at is not None else headers[cut_at:] if cut_at is not None else headers[-1:]
        for _, ws in chosen:
            if text_of(ws) == broad:
                continue
            parts = [w for w in ws if cuts[j] <= (w[0]+w[2])/2 < cuts[j+1]]
            name = text_of(parts).strip()
            if name and name not in fields:
                fields.append(name)
        col = " ".join(fields)
        group = next(((name, n) for gx, name, n in reversed(groups) if gx <= x+5), (broad, None))
        names.append((col, group))
    plausible = [name for name, _ in names if re.search(r"[A-Za-z%]", name)
                 and len(name.split()) <= 5 and not all(NUMBER.fullmatch(w) for w in name.split())]
    if len(plausible) < len(names) - 1:
        return [], []
    cells, matrix = [], [["row", *[("" if not group[0] else group[0] + " / ") + name for name, group in names]]]
    preceding_y = rows[dense_first][0]
    for row_no, (y, row) in enumerate(rows[dense_first:], 1):
        if y - preceding_y > 26:
            break
        label_words = [w for w in row if (w[0] + w[2])/2 < cuts[0]]
        label = text_of(label_words).strip()
        values = [w for w in row if (w[0]+w[2])/2 >= cuts[0] and is_value(w)]
        if not label or not values:
            break
        preceding_y = y
        line = [label]
        for j, (column, (group, sample)) in enumerate(names):
            in_cell = [w for w in row if cuts[j] <= (w[0]+w[2])/2 < cuts[j+1]]
            value = text_of(in_cell).strip()
            line.append(value)
            if not column or not value or not any(is_value(w) for w in in_cell):
                continue
            location = xy(in_cell)
            native = page.get_text("text", clip=[location[0]-.6, location[1]-.6,
                                    location[2]+.6, location[3]+.6]).strip()
            confidence = "native_match" if comparison(native) == comparison(value) else "review"
            marker = re.search(r"([*†‡]+)$", value)
            cells.append({"row": label, "column": column, "group": group, "sample_n": sample,
                          "row_number": row_no, "column_number": j+1, "value": value,
                          "detected": value, "native": native, "status": confidence,
                          "unit": unit(column, caption["text"]), "bbox": transform(page, location),
                          "label": caption["label"], "footnote": marker[1] if marker else ""})
        matrix.append(line)
    return cells, matrix


def collect_tables(page, warnings, page_number):
    """Keep grid candidates and focused coordinate recovery for captioned regions."""
    captions = find_captions(page)
    results, used = [], set()
    if hasattr(page, "find_tables") and page.rotation == 0 and len(page.get_drawings()) >= 3:
        try:
            from contextlib import redirect_stdout
            from io import StringIO
            with redirect_stdout(StringIO()):
                tables = page.find_tables().tables
            for table in tables:
                rows, grid = reread_grid(page, table)
                if len(rows) < 2:
                    continue
                box = list(table.bbox)
                matches = [cap for cap in captions if associates(box, cap)]
                info = {}
                if len(matches) == 1:
                    cap = matches[0]
                    cells, matrix = coordinate_cells(page, box, cap)
                    info.update(label=cap["label"], caption=cap["text"], semantic_cells=cells)
                    if cells:
                        used.add(cap["label"])
                        info["coordinate_rows"] = matrix
                review = (table.header.external or any(c is None or c["status"] != "exact" for r in grid for c in r)
                          or any(str(v).count("\n") > 4 for r in rows for v in r))
                text = table_text(info.get("coordinate_rows", rows))
                results.append(piece(text, kind="table", bbox=transform(page, box), rows=rows,
                                     cells_review=review, grid_cells=grid, method="grid+coordinate-readback", **info))
        except (ValueError, RuntimeError, TypeError, AttributeError, IndexError) as exc:
            warnings.append({"kind": "table_review", "pdf_page": page_number, "detail": str(exc)})
    for cap in captions:
        if cap["label"] in used:
            continue
        x0, y0, x1, _ = cap["bbox"]
        # A caption typically sits just below a borderless grid. Stop at the
        # closest preceding caption in the same column to avoid joining tables.
        previous = [other["bbox"][3] for other in captions if other["bbox"][3] < y0 and
                    min(x1, other["bbox"][2])-max(x0, other["bbox"][0]) > 45]
        box = [max(0, x0-4), max([0, y0-205, *previous]), min(page.cropbox.width, x1+5), y0-1]
        if box[3] <= box[1]:
            continue
        cells, matrix = coordinate_cells(page, box, cap)
        if len(cells) >= 6:
            display_boxes = [cell["bbox"] for cell in cells]
            bounds = transform(page, box)
            bounds[1] = max(bounds[1], min(c[1] for c in display_boxes)-45)
            bounds[3] = min(bounds[3], max(c[3] for c in display_boxes)+4)
            results.append(piece(table_text(matrix), kind="table", bbox=bounds, label=cap["label"],
                                 caption=cap["text"], rows=matrix, coordinate_rows=matrix, semantic_cells=cells,
                                 cells_review=any(cell["status"] != "native_match" for cell in cells),
                                 method="borderless-coordinate-readback"))
    return results


def cell_match(block, cell):
    candidates = block.get("semantic_cells", [])
    if not candidates:
        return None
    required = ("row", "column", "value", "group", "sample_n", "unit", "label", "pdf_page", "footnote")
    matches = [c for c in candidates if all(k not in cell or comparison(str(cell[k])) == comparison(str(c.get(k, "")))
                                             for k in required)]
    if len(matches) != 1 or matches[0]["status"] != "native_match":
        return False
    return matches[0]


def collect_plumber(page, warnings, password=None):
    """Fallback grid proposals read independently from the original PDF."""
    try:
        import pdfplumber
    except ImportError:
        warnings.append({"kind": "table_backend_unavailable", "pdf_page": page.number + 1,
                         "detail": "pdfplumber unavailable; use original-page review"})
        return []
    if page.rotation:
        warnings.append({"kind": "table_review", "pdf_page": page.number + 1,
                         "detail": "pdfplumber grid fallback requires an unrotated page"})
        return []
    results = []
    try:
        with pdfplumber.open(page.parent.name, password=password) as source:
            original = source.pages[page.number]
            for table in original.find_tables():
                rows, raw_grid = table.extract(), []
                for i, row in enumerate(table.rows):
                    cells = []
                    for j, cell in enumerate(row.cells):
                        if cell is None:
                            cells.append(None)
                            continue
                        suggested = (rows[i][j] or "") if i < len(rows) and j < len(rows[i]) else ""
                        reread = page.get_text("text", clip=cell).strip()
                        cells.append({"bbox": transform(page, cell), "detected": suggested,
                                      "native": reread, "status": "exact" if comparison(suggested) == comparison(reread) else "mismatch"})
                    raw_grid.append(cells)
                clean = [[value or "" for value in row] for row in rows]
                if len(clean) < 2:
                    continue
                box = list(table.bbox)
                candidates = [cap for cap in find_captions(page) if associates(box, cap)]
                info = {}
                if len(candidates) == 1:
                    cap = candidates[0]
                    cells, matrix = coordinate_cells(page, box, cap)
                    info = {"label": cap["label"], "caption": cap["text"], "semantic_cells": cells,
                            "coordinate_rows": matrix}
                results.append(piece(table_text(info.get("coordinate_rows") or clean), kind="table",
                                     bbox=transform(page, box), rows=clean, cells_review=True,
                                     grid_cells=raw_grid, method="pdfplumber+native-readback", **info))
    except Exception as exc:
        warnings.append({"kind": "table_review", "pdf_page": page.number + 1,
                         "detail": "pdfplumber failed: " + type(exc).__name__})
    return results
