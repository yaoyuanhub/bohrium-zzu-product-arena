"""Shared input validation and atomic UTF-8 writes."""

import json
import os
import tempfile
from pathlib import Path


def read_json(path):
    return parse_json(Path(path).read_text(encoding="utf-8-sig"))


def parse_json(text):
    def unique(items):
        result = {}
        for key, value in items:
            require(key not in result, f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    def invalid(value):
        raise ValueError(f"Invalid JSON constant: {value}")

    return json.loads(text, object_pairs_hook=unique, parse_constant=invalid)


def json_text(value):
    return json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def write_text(path, content):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n",
                                         dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_json(path, value):
    write_text(path, json_text(value))


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def text_list(value):
    return isinstance(value, list) and all(nonempty(item) for item in value)


def validate_inventory(inventory):
    require(isinstance(inventory, dict) and isinstance(inventory.get("blocks"), list),
            "Inventory needs a blocks array")
    require(text_list(inventory.get("warnings", [])), "Inventory warnings must be strings")
    seen = set()
    for index, block in enumerate(inventory["blocks"], 1):
        require(isinstance(block, dict) and nonempty(block.get("id")), f"Block {index} needs an id")
        key = block["id"]
        require(key not in seen, f"Duplicate inventory id: {key}")
        seen.add(key)
        require(nonempty(block.get("anchor")), f"{key}: missing anchor")
        require(isinstance(block.get("source"), str), f"{key}: source must be a string")
        require(nonempty(block["source"]) or nonempty(block.get("source_issue")),
                f"{key}: a blank original requires source_issue")
        if "source_issue" in block:
            require(nonempty(block["source_issue"]), f"{key}: invalid source_issue")
        if "pages" in block:
            pages = block["pages"]
            require(isinstance(pages, list) and pages and
                    all(type(page) is int and page > 0 for page in pages) and
                    sorted(set(pages)) == pages, f"{key}: pages must be increasing positive integers")
        require(text_list(block.get("protected", [])), f"{key}: invalid protected entries")
    return inventory


def validate_glossary(terms, ids):
    require(isinstance(terms, list), "Glossary must be an array")
    seen = []
    term_ids = set()
    for term in terms:
        require(isinstance(term, dict) and nonempty(term.get("source")) and
                nonempty(term.get("target")), "Each term needs source and target")
        scopes = term.get("ids", [])
        require(text_list(scopes) and (ids is None or set(scopes) <= ids) and len(set(scopes)) == len(scopes),
                f"{term['source']}: invalid glossary ids")
        for field in ("aliases", "source_aliases", "retired_target_terms", "ids"):
            values = term.get(field, [])
            require(text_list(values) and len(values) == len(set(values)) and all(
                    "|" not in value and value == value.strip() for value in values),
                    f"{term['source']}: invalid glossary {field}")
        for field in ("case_sensitive", "bind_quantity"):
            require(type(term.get(field, False)) is bool, f"{term['source']}: invalid {field}")
        term_id, origin = term.get("term_id"), term.get("source_segment_id")
        require(nonempty(term_id) and term_id not in term_ids, "Glossary term_id must be nonempty and unique")
        require(isinstance(origin, str) and isinstance(term.get("note"), str) and
                (not origin or ids is None or (origin in ids and (not scopes or origin in scopes))),
                f"{term_id}: glossary origin is outside the inventory or scope")
        term_ids.add(term_id)
        labels = {term["source"], *term.get("source_aliases", [])}
        for previous, previous_labels in seen:
            if term["case_sensitive"] and previous["case_sensitive"]:
                same = labels & previous_labels
            else:
                same = {label.casefold() for label in labels} & {label.casefold() for label in previous_labels}
            previous_ids = previous["ids"]
            overlaps = not scopes or not previous_ids or bool(set(scopes).intersection(previous_ids))
            require(not (same and overlaps), f"{term['source']}: overlapping glossary definitions")
        seen.append((term, labels))
    return terms
