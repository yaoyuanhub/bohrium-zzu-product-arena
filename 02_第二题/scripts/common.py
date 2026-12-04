"""Shared input validation and atomic UTF-8 writes."""

import json
import os
import tempfile
from pathlib import Path


def read_json(path):
    def unique(items):
        result = {}
        for key, value in items:
            require(key not in result, f"Duplicate JSON key: {key}")
            result[key] = value
        return result

    def invalid(value):
        raise ValueError(f"Invalid JSON constant: {value}")

    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=unique, parse_constant=invalid)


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
    seen = set()
    for term in terms:
        require(isinstance(term, dict) and nonempty(term.get("source")) and
                nonempty(term.get("target")), "Each term needs source and target")
        scopes = term.get("ids", [])
        require(text_list(scopes) and set(scopes) <= ids and len(set(scopes)) == len(scopes),
                f"{term['source']}: invalid glossary ids")
        require(text_list(term.get("aliases", [])), f"{term['source']}: invalid aliases")
        for field in ("case_sensitive", "bind_quantity"):
            require(type(term.get(field, False)) is bool, f"{term['source']}: invalid {field}")
        sensitive = term.get("case_sensitive", False)
        for previous, previous_sensitive, previous_ids in seen:
            same = (previous == term["source"] if sensitive and previous_sensitive
                    else previous.casefold() == term["source"].casefold())
            overlaps = not scopes or not previous_ids or bool(set(scopes) & previous_ids)
            require(not (same and overlaps), f"{term['source']}: overlapping glossary definitions")
        seen.add((term["source"], sensitive, frozenset(scopes)))
    return terms
