"""The portable, case-independent paragraph index."""
import json
from pathlib import Path

from common import Invalid, digest, nonempty, decode_json, within, write_json

SOURCE_KEYS = ("source_id", "paper_id", "document_id")
PARAGRAPH_KEYS = ("paragraph_id", "paragraphId", "paragraphID", "jats_paragraph_id", "jats_id", "pid")
TEXT_KEYS = ("text", "paragraph_text", "raw_text", "content", "body", "paragraph", "markdown")
PARAGRAPH_GROUPS = {"paragraphs", "items", "segments", "children", "body"}
DOI_GROUPS = {"paragraphs", "sections", "items", "children"}


def first_identifier(record, keys):
    for key in keys:
        value = record.get(key)
        if nonempty(value):
            return value.strip()
        if type(value) is int:
            return str(value)
    return None


def first_text(record):
    return next((record[key] for key in TEXT_KEYS if nonempty(record.get(key))), None)


def paragraphs(value, source, origin, parent=None):
    if isinstance(value, list):
        for child in value:
            yield from paragraphs(child, source, origin, parent)
    elif isinstance(value, dict):
        here = first_identifier(value, SOURCE_KEYS)
        if here is None and DOI_GROUPS & value.keys():
            here = first_identifier(value, ("doi",))
        here = here or source
        text = first_text(value)
        paragraph_id = first_identifier(value, PARAGRAPH_KEYS)
        if paragraph_id is None and text and parent in PARAGRAPH_GROUPS:
            paragraph_id = first_identifier(value, ("id",))
        if paragraph_id is not None and text:
            yield {"source_id": here, "paragraph_id": paragraph_id, "text": text, "origin_file": origin}
        for key, child in value.items():
            if isinstance(child, (dict, list)):
                yield from paragraphs(child, here, origin, key)


def material_files(root):
    def first_match(name):
        return next(iter(sorted(path for path in root.rglob(name) if path.is_file())), None)

    independent = [(role, first_match(f"{role}-material.json")) for role in ("primary", "secondary")]
    picked = [(role, path) for role, path in independent if path]
    if picked:
        return picked
    aggregate = first_match("material.json")
    return [("material", aggregate)] if aggregate else []


def run(input_dir, output):
    root = Path(input_dir).resolve()
    selected = material_files(root)
    if not selected:
        raise Invalid(f"No primary-material.json, secondary-material.json or material.json in {root}")
    materials, rows, seen, failed, warnings, errors = [], [], {}, [], [], []
    for role, path in selected:
        try:
            raw = within(root, path.relative_to(root)).read_bytes()
            document = decode_json(raw)
        except (OSError, ValueError) as error:
            failure = {"file": path.name, "error": str(error)}
            materials.append(failure)
            failed.append(failure)
            warnings.append(f"{path.name}: cannot read this original")
            continue
        materials.append({"file": path.name, "sha256": digest(raw)})
        for paragraph in paragraphs(document, role, path.name):
            key = paragraph["source_id"], paragraph["paragraph_id"]
            folded = " ".join(paragraph["text"].split())
            if key not in seen:
                seen[key] = folded
                rows.append(paragraph)
            elif seen[key] != folded:
                errors.append(f"{key[0]}/{key[1]} in {path.name}: conflicting text for an existing paragraph")
    source_ids = sorted({item["source_id"] for item in rows})
    if len(selected) < 2:
        warnings.append("Only one material file was selected; two independent originals are expected")
    if len(source_ids) < 2:
        warnings.append("Fewer than two article identities have usable text")
    if not rows:
        errors.append("No usable paragraphs were found in the selected materials")
    index = {"schema_version": "1.0", "paragraphs": rows, "materials": materials, "source_ids": source_ids,
             "paragraph_count": len(rows), "expected_independent_sources": 2,
             "incomplete": bool(len(selected) < 2 or failed or len(source_ids) < 2 or not rows),
             "failed_materials": failed, "warnings": warnings, "errors": errors}
    output = Path(output).resolve()
    write_json(output, index)
    print(json.dumps({"index": str(output), "paragraph_count": len(rows), "source_ids": source_ids,
                      "incomplete": index["incomplete"], "warnings": len(warnings), "errors": len(errors)},
                     ensure_ascii=True))
    return 2 if errors else 0
