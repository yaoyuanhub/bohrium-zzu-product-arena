"""Read and write portable source, glossary and translation records."""

import csv
import hashlib
import io
import json
from pathlib import Path

from common import nonempty, parse_json, require, text_list, validate_glossary, validate_inventory


ROLES = ("title", "abstract", "heading", "body", "list", "caption", "figure_caption",
         "table_caption", "table_header", "table", "table_row", "formula", "equation",
         "footnote", "bibliography", "reference", "page_number")
TSV_FIELDS = ("term_id", "source_term", "target_term", "source_segment_id", "note",
              "source_aliases", "retired_target_terms", "aliases", "ids",
              "case_sensitive", "bind_quantity")
LIST_FIELDS = ("source_aliases", "retired_target_terms", "aliases", "ids")
BOOL_FIELDS = ("case_sensitive", "bind_quantity")


def digest(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def jsonl(rows):
    return "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows)


def read_rows(path):
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() != ".jsonl":
        return parse_json(text)
    rows = []
    for number, line in enumerate(text.split("\n"), 1):
        if line.strip():
            try:
                rows.append(parse_json(line))
            except ValueError as exc:
                raise ValueError(f"{path.name} line {number}: {exc}") from exc
    return rows


def location_fields(location, key):
    require(isinstance(location, dict) and nonempty(location.get("anchor")) and
            location.get("role") in ROLES and isinstance(location.get("section"), str),
            f"{key}: source_location requires an anchor, section and recognized role")
    result = {"anchor": location["anchor"], "source_location": location}
    for start_name, end_name in (("page_start", "page_end"), ("sentence_start", "sentence_end")):
        start, end = location.get(start_name), location.get(end_name)
        if start_name in location or end_name in location:
            require(type(start) is int and type(end) is int and 0 < start <= end,
                    f"{key}: invalid {start_name}/{end_name}")
    if "pages" in location or "page_start" in location:
        start, end = location.get("page_start"), location.get("page_end")
        require(start is not None and end is not None and end - start < 10000,
                f"{key}: page range needs both endpoints")
        pages = location.get("pages", list(range(start, end + 1)))
        require(isinstance(pages, list) and pages and all(type(page) is int for page in pages) and
                pages == sorted(set(pages)) and pages[0] == start and pages[-1] == end,
                f"{key}: pages conflict with physical page endpoints")
        result["pages"] = pages
    return result


def load_inventory(path):
    data = read_rows(path)
    if isinstance(data, list):
        blocks = []
        for row in data:
            require(isinstance(row, dict) and nonempty(row.get("segment_id")),
                    "Each source row needs segment_id")
            key = row["segment_id"]
            loc = location_fields(row.get("source_location"), key)
            for name, value in {"id": key, **loc}.items():
                require(name not in row or row[name] == value, f"{key}: conflicting {name}")
            require("pages" not in row or row["pages"] == loc.get("pages"), f"{key}: conflicting pages")
            blocks.append({**row, "id": key, **loc})
        return validate_inventory({"blocks": blocks, "warnings": []})
    validate_inventory(data)
    for block in data["blocks"]:
        key = block["id"]
        location = block.get("source_location")
        if location is None:
            location = {"anchor": block["anchor"], "section": "", "role": block.get("role", "body")}
            if "pages" in block:
                pages = block["pages"]
                location.update(page_start=pages[0], page_end=pages[-1], pages=pages)
        loc = location_fields(location, key)
        require(block["anchor"] == loc["anchor"] and block.get("pages", loc.get("pages")) == loc.get("pages"),
                f"{key}: draft and structured locations conflict")
        require(block.get("segment_id", key) == key, f"{key}: draft and structured IDs conflict")
        block.update(loc)
    return data


def source_rows(inventory):
    for block in inventory["blocks"]:
        row = {"segment_id": block["id"], "source": block["source"],
               "source_location": block["source_location"]}
        for field in ("protected", "source_issue"):
            if field in block:
                row[field] = block[field]
        yield row


def split_cell(cell):
    return [part.strip() for part in cell.split("|") if part.strip()]


def parse_tsv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        headers = reader.fieldnames or []
        require(len(set(headers)) == len(headers) and set(TSV_FIELDS[:5]) <= set(headers) <= set(TSV_FIELDS),
                "TSV requires unique, documented headers including the five core columns")
        terms = []
        for row in reader:
            require(None not in row and all(value is not None for value in row.values()),
                    f"Malformed glossary TSV line {reader.line_num}")
            term = {"term_id": row["term_id"], "source": row["source_term"], "target": row["target_term"],
                    "source_segment_id": row["source_segment_id"], "note": row["note"]}
            require(nonempty(term["source_segment_id"]), f"{term['term_id']}: missing source_segment_id")
            for field in LIST_FIELDS:
                term[field] = split_cell(row.get(field, ""))
            for field in BOOL_FIELDS:
                value = row.get(field, "").lower()
                require(value in {"", "true", "false"}, f"{term['term_id']}: {field} must be true or false")
                term[field] = value == "true"
            terms.append(term)
        return terms


def load_terms(path, ids=None):
    data = parse_tsv(path) if path.suffix.lower() == ".tsv" else read_rows(path)
    require(isinstance(data, list), "Glossary must be a TSV or JSON array")
    terms = []
    for raw in data:
        require(isinstance(raw, dict), "Glossary entries must be objects")
        source = raw.get("source", raw.get("source_term"))
        target = raw.get("target", raw.get("target_term"))
        require(nonempty(source) and nonempty(target), "Each term needs its source and target")
        require(raw.get("source_term", source) == source and raw.get("target_term", target) == target,
                "Conflicting source or target term fields")
        term = {"term_id": raw.get("term_id", "term-" + digest(source)[:12]),
                "source": source, "target": target, "source_segment_id": raw.get("source_segment_id", ""),
                "note": raw.get("note", ""), **{key: raw.get(key, []) for key in LIST_FIELDS},
                **{key: raw.get(key, False) for key in BOOL_FIELDS}}
        terms.append(term)
    return validate_glossary(terms, ids)


def glossary_text(terms):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, delimiter="\t", lineterminator="\n")
    writer.writerow(TSV_FIELDS)
    for term in terms:
        writer.writerow([term["term_id"], term["source"], term["target"], term["source_segment_id"],
                         term["note"], *("|".join(term[key]) for key in LIST_FIELDS),
                         *("true" if term[key] else "false" for key in BOOL_FIELDS)])
    return stream.getvalue()


def validate_range_notes(notes, inventory):
    require(isinstance(notes, list), "Exclusions must be an array")
    for note in notes:
        require(isinstance(note, dict) and all(nonempty(note.get(key)) for key in ("source", "reason")),
                "Each exclusion requires verbatim source and reason")
        location_fields(note.get("source_location"), "excluded source")
    inventory["exclusions"] = notes


def internal_translation(row):
    if not isinstance(row, dict) or "segment_id" not in row:
        return row
    canonical = {"id": row["segment_id"], "text": row.get("target")}
    require(all(key not in row or row[key] == val for key, val in canonical.items()),
            f"{row['segment_id']}: inconsistent translation fields")
    return {**row, **canonical}


def translation_rows(rows):
    for row in rows:
        yield {"segment_id": row["id"], "source": row["source"], "source_location": row["source_location"],
               "target": row["translation"], "glossary_ids": row["glossary_ids"],
               "translation_note": row["translation_note"], "status": row["status"],
               **{key: row[key] for key in ("antecedent", "term_links", "review_notes") if row.get(key)}}
