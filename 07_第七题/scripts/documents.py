"""Source discovery, deterministic cards, retrieval and selected evidence."""
from collections import Counter, defaultdict
from contextlib import redirect_stdout
import csv
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from common import Problem, exact, inside, load, norm, pointer, sha
from library import DOI, doi

WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def structured(path):
    if path.suffix.lower() in {".csv", ".tsv"}:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, delimiter="\t" if path.suffix.lower() == ".tsv" else ",", strict=True)
            header = next(reader, [])
            if not header or not all(h.strip() for h in header) or len(set(header)) != len(header):
                raise Problem(f"Invalid or duplicate headers in {path.name}")
            previous_line = reader.line_num
            for index, row in enumerate(reader, 1):
                if len(row) != len(header):
                    raise Problem(f"Record {index} in {path.name} has the wrong number of fields")
                locators = {key: {"record": index, "start_line": previous_line+1, "end_line": reader.line_num, "column": j}
                            for j, key in enumerate(header, 1)}
                previous_line = reader.line_num
                yield index, dict(zip(header, row)), locators
        return

    def walk(node, path, inherited, inherited_positions):
        if isinstance(node, dict):
            fields, positions = dict(inherited), dict(inherited_positions)
            for key, value in node.items():
                if isinstance(value, (list, dict)):
                    fields.pop(key, None)
                    positions.pop(key, None)
                else:
                    fields[key], positions[key] = value, pointer(path + [key])
            for key, value in node.items():
                if isinstance(value, (list, dict)):
                    yield from walk(value, path + [key], fields, positions)
            if any(not isinstance(value, (list, dict)) for value in node.values()):
                yield pointer(path), fields, positions
        elif isinstance(node, list):
            for index, child in enumerate(node):
                yield from walk(child, path + [index], inherited, inherited_positions)

    yield from walk(load(path), [], {}, {})


def lookup(path, field, where, record=None):
    hits = []
    for marker, fields, positions in structured(path):
        if record is not None and marker != record:
            continue
        if field not in fields or field not in positions or any(k not in fields or fields[k] != v or type(fields[k]) is not type(v) for k, v in where.items()):
            continue
        if path.suffix.lower() == ".json" and positions[field] != marker + pointer([field]):
            continue
        hits.append({"record": marker, "field": field, "locator": positions[field], "value": fields[field],
                     "where": where, "where_locators": {key: positions[key] for key in where}})
    return hits


def split_text(text):
    for match in re.finditer(r"\S[^\n]*(?:\n(?!\s*\n)[^\n]+)*", text):
        yield match.start(), match.group().rstrip(), {"line": text.count("\n", 0, match.start()) + 1}


def extract(root, name, extra=None, grids=None):
    path = inside(root, name)
    fmt = path.suffix.lower()
    fingerprint = sha(path)
    source_id = hashlib.sha256(name.encode()).hexdigest()[:8]
    cards, notes = [], []

    def add(kind, quote, start, page=None, **attrs):
        if quote.strip() or kind == "table":
            identity = attrs.pop("stable_key", None)
            ordinal = hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16] if identity else len(cards)+1
            cards.append(dict(id=f"{fingerprint[:18]}-{source_id}-{ordinal}", kind=kind, original=name, file=name,
                              original_sha256=fingerprint, quote=quote, start=start, page=page,
                              location=attrs.pop("location", {}), **attrs))

    if fmt in {".csv", ".tsv", ".json"}:
        for marker, fields, positions in structured(path):
            add("record", " | ".join(f"{k}: {v}" for k, v in fields.items()), 0, fields=fields,
                location={"record": marker, "fields": positions})
    elif fmt == ".pdf":
        try:
            import fitz
        except ImportError:
            fitz = None
        if fitz is not None:
            with fitz.open(path) as pdf:
                for page in pdf:
                    number = page.number + 1
                    for block in page.get_text("blocks"):
                        if block[6] == 0:
                            add("text", block[4], 0, number, box=list(block[:4]), location={"block": block[5]})
                    if not page.get_text().strip():
                        notes.append({"status": "image-review", "source": name, "page": number})
                    if not hasattr(page, "find_tables"):
                        continue
                    try:
                        with redirect_stdout(sys.stderr):
                            tables = page.find_tables().tables
                    except (RuntimeError, ValueError):
                        notes.append({"status": "table-extraction-limited", "source": name, "page": number})
                        continue
                    for index, table in enumerate(tables):
                        matrix = table.extract()
                        geometry = [[list(cell) if cell else None for cell in row.cells] for row in table.rows]
                        caption = next((c["quote"].strip() for c in reversed(cards)
                                        if c["page"] == number and c.get("box") and
                                        c["box"][3] <= table.bbox[1] and re.match(r"^\s*(?:Table|表)\s*\d", c["quote"], re.I)), "")
                        add("table", caption + "\n" + "\n".join(" | ".join(value or "" for value in row) for row in matrix), 0,
                            number, box=list(table.bbox), caption=caption, matrix=matrix,
                            geometry=geometry, words=[list(w) for w in page.get_text("words", clip=table.bbox)],
                            location={"table": index})
        elif shutil.which("pdftotext"):
            call = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", str(path), "-"],
                                  capture_output=True, check=False, timeout=45)
            if call.returncode:
                raise Problem("pdftotext could not read " + name)
            for page, text in enumerate(call.stdout.decode("utf-8").rstrip("\f").split("\f"), 1):
                if not text.strip():
                    notes.append({"status": "image-review", "source": name, "page": page})
                for start, quote, loc in split_text(text):
                    add("text", quote, start, page, location=loc)
            notes.append({"status": "pdf-geometry-unavailable", "source": name})
        else:
            notes.append({"status": "pdf-extraction-unavailable", "source": name})
    elif fmt in {".xml", ".jats", ".docx"}:
        if fmt == ".docx":
            with ZipFile(path) as archive:
                tree = ET.fromstring(archive.read("word/document.xml"))
            rows = ["".join(node.text or "" for node in paragraph.iter(WORD+"t")) for paragraph in tree.iter(WORD+"p")]
        else:
            tree = ET.parse(path).getroot()
            rows = ["".join(node.itertext()) for node in tree.iter() if node.tag.rsplit("}", 1)[-1] in
                    {"article-title", "title", "p", "caption", "abstract", "td", "th"}]
        for index, quote in enumerate(rows):
            add("text", quote, 0, location={"element": index})
    else:
        for start, quote, loc in split_text(path.read_text(encoding="utf-8-sig")):
            add("text", quote, start, location=loc)
    for entry in extra or []:
        if entry["original"] == name:
            card = crop(root, name, entry["page"], entry["box"], entry["quote"])
            if card["crop_sha256"] != entry["crop_sha256"]:
                raise Problem("Transcription crop changed")
            add("transcript", entry["quote"], 0, entry["page"], box=entry["box"],
                crop_sha256=entry["crop_sha256"], manually_read=True, stable_key=entry)
    for grid in grids or []:
        if grid["original"] != name:
            continue
        result = manual_table(root, grid)
        add("table", result["quote"], 0, grid["page"], box=result["box"], caption=grid.get("caption", ""),
            notes=result["notes"], matrix=result["matrix"], geometry=result["geometry"], words=result["words"],
            header_rows=result["header_rows"], location={"manual_table": grid}, stable_key=grid)
    return cards, notes


def manual_table(root, grid):
    try:
        import fitz
    except ImportError as exc:
        raise Problem("Manual table grids require PyMuPDF") from exc
    name, number, xs, ys = (grid[key] for key in ("original", "page", "x", "y"))
    header_rows = grid.get("header_rows", 1)
    if type(number) is not int or number < 1 or type(header_rows) is not int or not 1 <= header_rows < len(ys)-1:
        raise Problem("Physical page and valid header row count are required")
    for axis in (xs, ys):
        if not 2 <= len(axis) <= 100 or any(not math.isfinite(value) for value in axis) or sorted(set(axis)) != axis:
            raise Problem("Table boundaries must be finite, strictly increasing coordinates")
    with fitz.open(inside(root, name)) as pdf:
        if number > len(pdf):
            raise Problem("Table page outside PDF")
        page = pdf[number-1]
        bounds = fitz.Rect(xs[0], ys[0], xs[-1], ys[-1])
        if not page.rect.contains(bounds):
            raise Problem("Table grid is outside the physical page")
        caption = grid.get("caption", "")
        if caption and norm(caption) not in norm(page.get_text()):
            raise Problem("Table caption is not visible on its specified page")
        geometry = [[[start, upper, end, lower] for start, end in zip(xs, xs[1:])]
                    for upper, lower in zip(ys, ys[1:])]
        matrix = [[page.get_text("text", clip=fitz.Rect(cell), sort=True).strip() for cell in row] for row in geometry]
        note_text = ""
        if grid.get("note_box"):
            note_box = fitz.Rect(grid["note_box"])
            if note_box.is_empty or not page.rect.contains(note_box):
                raise Problem("Table note box outside physical page")
            note_text = page.get_text("text", clip=note_box).strip()
        quote = "\n".join([caption, *(" | ".join(row) for row in matrix), note_text])
        return {"box": list(bounds), "matrix": matrix, "geometry": geometry, "quote": quote, "notes": note_text,
                "header_rows": header_rows, "words": [list(word) for word in page.get_text("words", clip=bounds)]}


def crop(root, name, page, box, quote, output=None):
    if not isinstance(quote, str) or not quote.strip():
        raise Problem("A checked transcription is required")
    try:
        import fitz
    except ImportError as exc:
        raise Problem("Transcription crops require PyMuPDF") from exc
    path = inside(root, name)
    if type(page) is not int or page < 1 or len(box) != 4:
        raise Problem("Physical page and four box coordinates are required")
    with fitz.open(path) as pdf:
        if page > len(pdf):
            raise Problem("Physical page outside PDF")
        rect = fitz.Rect(box)
        original = pdf[page - 1]
        if rect.is_empty or not original.rect.contains(rect):
            raise Problem("Crop outside physical page")
        png = original.get_pixmap(clip=rect, matrix=fitz.Matrix(2, 2)).tobytes("png")
    if output:
        Path(output).write_bytes(png)
    return {"original": name, "original_sha256": sha(path), "quote": quote, "page": page, "box": box,
            "crop_sha256": hashlib.sha256(png).hexdigest(), "manually_read": True}


def words(text):
    result = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*|[\u3400-\u9fff]+", text.casefold())
    return [piece for token in result for piece in
            ([token[i:i+2] for i in range(len(token)-1)] if len(token)>1 and "\u3400" <= token[0] <= "\u9fff" else [token])]


class Search:
    def __init__(self, cards):
        self.cards = cards
        self.index = defaultdict(dict)
        self.length = []
        for i, card in enumerate(cards):
            counts = Counter(words(card["quote"]))
            self.length.append(sum(counts.values()))
            for term, count in counts.items():
                self.index[term][i] = count
        self.average = sum(self.length) / max(len(cards), 1) or 1

    def rank(self, queries, limit=6):
        fused = defaultdict(float)
        for query in queries:
            scores = defaultdict(float)
            for term in set(words(query)):
                postings = self.index.get(term, {})
                weight = math.log1p((len(self.cards)-len(postings)+.5)/(len(postings)+.5))
                for i, count in postings.items():
                    scores[i] += weight * count * 2.2/(count + 1.2*(.25 + .75*self.length[i]/self.average))
            for rank, i in enumerate(sorted(scores, key=lambda x: (-scores[x], x))[:50], 1):
                fused[i] += 1/(rank+25)
        selected = sorted(fused, key=lambda x: (-fused[x], x))[:limit]
        table = next((i for i in sorted(fused, key=lambda x: (-fused[x], x)) if self.cards[i]["kind"] == "table"), None)
        if table is not None and selected and table not in selected and re.search(r"table|row|column|表|行|列", " ".join(queries), re.I):
            selected[-1] = table
        return [self.cards[i] for i in selected]


def header_matches(cards, item):
    title = norm(item.get("title", ""))
    identifier = doi(item.get("DOI", ""))
    header = []
    for card in cards[:10]:
        if card.get("page") not in (None, 1) or card["kind"] != "text":
            continue
        quote = re.split(r"(?im)^\s*(?:references|bibliography|参考文献)\s*$", card["quote"])[0]
        header.append(quote)
        if quote != card["quote"] or re.search(r"(?im)^\s*(?:abstract|摘要)\b", quote):
            break
    pool = "\n".join(header)
    ids = {doi(m.group().rstrip(".")) for m in DOI.finditer(pool)}
    return bool(len(title) >= 12 and title in norm(pool) and
                (not ids or identifier in ids) and len(ids) <= 1)


def select(root, card, pick, field_evidence=False):
    path = inside(root, card["original"])
    if sha(path) != card["original_sha256"]:
        raise Problem("Selected original changed")
    result = {"file": card["original"], "sha256": card["original_sha256"], "card": card["id"],
              "page": card["page"], "locator": card["location"]}
    if "field" in pick:
        if card["kind"] != "record":
            raise Problem("Field selector requires a structured record")
        hits = lookup(path, pick["field"], pick.get("where", {}), card["location"]["record"])
        if len(hits) != 1:
            raise Problem("Selected field and conditions do not match the same record")
        return dict(result, **hits[0])
    if "cell" in pick:
        if card["kind"] != "table":
            raise Problem("Cell selector requires a table")
        cell = pick["cell"]
        matrix = card["matrix"]
        headers = [" / ".join(str(value) for value in col if value) for col in zip(*matrix[:card.get("header_rows", 1)])]
        row, col = cell["row"], cell["column"]
        if isinstance(row, str):
            rows = [i for i, values in enumerate(matrix) if values and norm(values[0]) == norm(row)]
            row = rows[0] + 1 if len(rows) == 1 else 0
        if isinstance(col, str):
            cols = [i for i, label in enumerate(headers) if norm(label) == norm(col)]
            col = cols[0] + 1 if len(cols) == 1 else 0
        if type(row) is not int or type(col) is not int or not (1 <= row <= len(matrix) and 1 <= col <= len(matrix[row-1])):
            raise Problem("Table row and column must select a unique physical cell")
        value = matrix[row-1][col-1]
        if not value or "unit" in cell and cell["unit"] not in "\n".join([value, headers[col-1], card.get("caption", ""), card.get("notes", "")]):
            raise Problem("Empty table cell or unit not visible at selected column")
        if "quote" in pick:
            exact(value, pick["quote"], pick)
        return dict(result, cell={"row": row, "column": col}, value=value, quote=value,
                    box=card["geometry"][row-1][col-1], row_label=matrix[row-1][0], column_label=headers[col-1],
                    table_note=card.get("notes", ""))
    if card["kind"] in {"table", "record"}:
        raise Problem("Select a table cell or a field instead of quoting an entire record")
    quote = pick.get("quote", card["quote"])
    start, end = exact(card["quote"], quote, pick)
    for word in pick.get("must_contain", []):
        if word not in quote:
            raise Problem(f"Selected quote lacks {word!r}")
    terms = pick.get("same_clause", [])
    if terms and not any(all(term in clause for term in terms) for clause in re.split(r"[;；。!?！？\n]|,\s*(?:while|whereas|but)\b", quote, flags=re.I)):
        raise Problem("Selected terms do not occur in one clause")
    result.update(quote=quote, context=card["quote"], start=card["start"]+start, end=card["start"]+end)
    for attr in ("box", "crop_sha256", "manually_read"):
        if attr in card:
            result[attr] = card[attr]
    if field_evidence:
        result["header_position"] = (card["page"] in (None, 1) and card["start"] < 2500 and
                                     (not card.get("box") or card["box"][1] < 500) and
                                     not re.search(r"(?im)^\s*(?:references|bibliography|参考文献)\s*$", card["quote"]))
    return result


def numeric_values(text):
    return [Decimal(value) for value in re.findall(r"(?<![\w.])[+\-−]?\d[\d,]*(?:\.\d+)?", str(text).replace("−", "-").replace(",", ""))]


def calculate(rule, proofs, final):
    operands = []
    for operand in rule["operands"]:
        index = operand["proof"]
        if type(index) is not int or not 0 <= index < len(proofs):
            raise Problem("Calculation operand has an invalid proof index")
        proof = proofs[index]
        value = proof.get("value", proof.get("quote"))
        unit_text = " ".join(str(part) for part in (value, proof.get("column_label", ""), proof.get("field", "")))
        if not re.search(r"%|percent|百分", unit_text, re.I):
            raise Problem("Calculation requires source percentage units")
        selected = numeric_values(value)
        requested = Decimal(str(operand["value"]))
        if selected != [requested] or not requested.is_finite():
            raise Problem("Calculation operand must match the single value in its selected proof")
        operands.append(requested)
    baseline, followup = operands
    delta = followup - baseline
    kind = rule["kind"]
    if kind == "relative-percent" and baseline:
        delta = delta / baseline * 100
    elif kind != "percentage-points":
        raise Problem("Unknown calculation or zero relative denominator")
    places = rule.get("places", 1)
    if type(places) is not int or not 0 <= places <= 8:
        raise Problem("Invalid decimal precision")
    rounded = delta.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
    phrase = rule["claim_text"]
    values = numeric_values(phrase)
    points = bool(re.search(r"percentage points?|百分点|\bpp\b", phrase, re.I))
    if phrase not in final or len(values) != 1 or points != (kind == "percentage-points") or not points and not re.search(r"%|percent|百分之", phrase, re.I):
        raise Problem("Calculation phrase is absent or has an incompatible unit")
    decrease = bool(re.search(r"decreas|reduc|declin|降|减", phrase, re.I))
    increase = bool(re.search(r"increas|r(o|i)se|增|升", phrase, re.I))
    if (decrease and rounded >= 0 or increase and rounded <= 0 or
            (abs(rounded) if decrease else rounded) != values[0]):
        raise Problem("Claim phrase disagrees with computed value or direction")
    return dict(rule, result=str(delta), rounded=str(rounded), rounding="half-up")
