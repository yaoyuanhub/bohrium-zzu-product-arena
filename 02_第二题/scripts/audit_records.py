"""Read the public JSONL and TSV formats while retaining input line numbers."""

import csv
import io
from dataclasses import dataclass

from common import json_text, nonempty, parse_json, text_list
from records import BOOL_FIELDS, LIST_FIELDS, TSV_FIELDS


class Findings:
    def __init__(self):
        self.items = []
        self.format_errors = 0

    def add(self, code, message, severity="error", **context):
        self.items.append({"severity": severity, "code": code, "message": message, **context})

    def malformed(self, code, message, **context):
        self.format_errors += 1
        self.add(code, message, **context)


class GlossaryHeaderError(ValueError):
    """A TSV cannot be interpreted without all five required headers."""


@dataclass
class Row:
    data: dict
    line: int
    pages: tuple

    @property
    def id(self):
        return self.data["segment_id"]

    @property
    def location(self):
        return self.data["source_location"]


def ordered_pair(start, end):
    return type(start) is int and type(end) is int and 0 < start <= end


def valid_sentence_range(value):
    if isinstance(value, list):
        return len(value) == 2 and ordered_pair(*value)
    if isinstance(value, dict):
        return ordered_pair(value.get("start"), value.get("end"))
    return nonempty(value) or (type(value) is int and value > 0)


def parse_location(location):
    if not isinstance(location, dict) or not nonempty(location.get("role")):
        raise ValueError("source_location needs an object with a nonempty role.")
    anchor, section = location.get("anchor"), location.get("section")
    if "anchor" in location and not nonempty(anchor):
        raise ValueError("source_location.anchor must be a nonempty string when supplied.")
    if not isinstance(section, str) or (not section.strip() and not anchor):
        raise ValueError("source_location.section must be nonempty unless a legacy anchor is supplied.")
    if "sentence_range" in location and not valid_sentence_range(location["sentence_range"]):
        raise ValueError("source_location.sentence_range is not a positive range or a nonempty label.")
    if "sentence_start" in location or "sentence_end" in location:
        if not ordered_pair(location.get("sentence_start"), location.get("sentence_end")):
            raise ValueError("source_location sentence endpoints must be positive increasing integers.")

    explicit = "page_start" in location or "page_end" in location
    start, end = location.get("page_start"), location.get("page_end")
    if explicit and not ordered_pair(start, end):
        raise ValueError("source_location page endpoints must be positive increasing integers.")
    if "pages" in location:
        pages = location["pages"]
        if (not isinstance(pages, list) or not pages or any(type(p) is not int or p <= 0 for p in pages)
                or pages != sorted(set(pages)) or (explicit and (pages[0], pages[-1]) != (start, end))):
            raise ValueError("source_location.pages must be unique, ordered, positive and match any endpoints.")
        return tuple(pages)
    if explicit:
        if end - start >= 10000:
            raise ValueError("A single source location cannot span more than 10,000 physical pages.")
        return tuple(range(start, end + 1))
    if anchor:
        return ()
    raise ValueError("An unanchored source_location needs page_start and page_end.")


def parse_ledger(raw, kind, findings):
    rows = []
    input_count = 0
    required = {"segment_id": nonempty, "source": lambda v: isinstance(v, str)}
    if kind == "translation":
        required.update({key: lambda v: isinstance(v, str) for key in ("target", "translation_note", "status")})
        required["glossary_ids"] = lambda v: text_list(v) and len(set(v)) == len(v)
    for line, value in enumerate(raw.split(b"\n"), 1):
        if line == 1 and value.startswith(b"\xef\xbb\xbf"):
            value = value[3:]
        if not value.strip():
            continue
        input_count += 1
        context = {"file": kind, "line": line}
        try:
            row = parse_json(value.decode("utf-8"))
            json_text(row).encode("utf-8")
        except (ValueError, RecursionError) as exc:
            findings.malformed("invalid_json", f"Invalid UTF-8 JSONL record: {exc}", **context)
            continue
        if not isinstance(row, dict):
            findings.malformed("invalid_record", "A nonblank JSONL line must contain an object.", **context)
            continue
        if nonempty(row.get("segment_id")):
            context["segment_id"] = row["segment_id"]
        before = findings.format_errors
        for field in (*required, "source_location"):
            if field not in row:
                code = "missing_source_field" if kind == "source" else "missing_field"
                findings.malformed(code, f"Missing required field {field}.", field=field, **context)
            elif field in required and not required[field](row[field]):
                findings.malformed("invalid_field_type", f"Invalid value or type for {field}.", field=field, **context)
        if "source_location" in row:
            try:
                pages = parse_location(row["source_location"])
            except ValueError as exc:
                findings.malformed("invalid_location", str(exc), field="source_location", **context)
        if "protected" in row and not text_list(row["protected"]):
            findings.malformed("invalid_field_type", "protected must be an array of nonempty strings.",
                               field="protected", **context)
        if before == findings.format_errors:
            rows.append(Row(row, line, pages))
    if kind == "translation" and not input_count:
        findings.malformed("empty_translation_file", "Translation JSONL contains no records.", file=kind)
    return rows, input_count


def list_cell(value):
    if not value.strip():
        return []
    # The double separator is public. The single separator reads existing ledgers.
    separator = " || " if " || " in value else "|"
    return list(dict.fromkeys(item.strip() for item in value.split(separator) if item.strip()))


def conflict(term, earlier):
    if term["ids"] and earlier["ids"] and not set(term["ids"]).intersection(earlier["ids"]):
        return False
    exact = term["case_sensitive"] and earlier["case_sensitive"]
    normalize = str if exact else str.casefold
    same = {normalize(label) for label in (term["source"], *term["source_aliases"])} & {
        normalize(label) for label in (earlier["source"], *earlier["source_aliases"])}
    return same and term["target"] != earlier["target"]


def parse_glossary(raw, findings):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeError as exc:
        findings.malformed("invalid_glossary_row", f"Glossary is not UTF-8: {exc}", file="glossary")
        return {}, 0
    reader = csv.reader(io.StringIO(text, newline=""), delimiter="\t", strict=True)
    try:
        header = next(reader, [])
    except csv.Error as exc:
        raise GlossaryHeaderError(f"Invalid glossary header: {exc}") from exc
    if len(set(header)) != len(header) or not set(TSV_FIELDS[:5]).issubset(header):
        raise GlossaryHeaderError("The glossary needs the five unique required TSV headers.")
    terms, input_count = {}, 0
    try:
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue
            input_count += 1
            context = {"file": "glossary", "line": reader.line_num}
            if len(cells) != len(header):
                findings.malformed("invalid_glossary_row", "Glossary row length differs from the header.", **context)
                continue
            row = dict(zip(header, cells))
            missing = [key for key in TSV_FIELDS[:4] if not nonempty(row[key])]
            invalid = [field for field in BOOL_FIELDS if row.get(field, "").strip().lower() not in {"", "true", "false"}]
            if missing or invalid:
                findings.malformed("invalid_glossary_row", "Blank required term values or invalid Boolean values.",
                                   fields=missing + invalid, **context)
                continue
            term_id = row["term_id"].strip()
            term = {"term_id": term_id, "source": row["source_term"].strip(), "target": row["target_term"].strip(),
                    "source_segment_id": row["source_segment_id"].strip(), "note": row["note"].strip(),
                    **{field: list_cell(row.get(field, "")) for field in LIST_FIELDS},
                    **{field: row.get(field, "").strip().lower() == "true" for field in BOOL_FIELDS},
                    "line": reader.line_num}
            if term_id in terms:
                findings.add("duplicate_term_id", f"Glossary ID {term_id} has another row.",
                             term_id=term_id, first_line=terms[term_id]["line"], **context)
                continue
            for earlier in terms.values():
                if conflict(term, earlier):
                    findings.add("conflicting_glossary_mapping", f"Conflicting locked translations for {term['source']}.",
                                 term_id=term_id, source_term=term["source"], expected_target=earlier["target"],
                                 actual_target=term["target"], first_line=earlier["line"], **context)
            terms[term_id] = term
    except csv.Error as exc:
        input_count += 1
        findings.malformed("invalid_glossary_row", f"Invalid TSV data: {exc}", file="glossary", line=reader.line_num)
    return terms, input_count
