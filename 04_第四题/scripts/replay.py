"""Independently reopen original materials and replay anchored witnesses."""
import argparse
from pathlib import Path
import sys

from common import digest, encode, load, under
from evidence import evidence_id
from materials import extract
from numeric import rates


def replay(ledger, root):
    files, checks, visual, errors, seen = {}, 0, 0, [], set()

    def source(name, sha, view, version):
        if name not in files:
            path = under(root, name)
            if digest(path) != sha:
                raise ValueError("original SHA-256 differs")
            files[name] = extract(path, name, expected=view)
        doc = files[name]
        if (doc["sha256"], doc["view"], doc["extractor_version"]) != (sha, view, version):
            raise ValueError("source version or extraction view differs")
        return doc

    def witness(item):
        nonlocal checks, visual
        identifier = item.get("id")
        try:
            if evidence_id(item) != identifier:
                raise ValueError("evidence ID disagrees with its anchor")
            doc = source(item["file"], item["source_sha256"], item["view"], item["extractor_version"])
            block = doc["blocks"][item["locator"]]
            if "region" in item:
                visual += int(identifier not in seen)
            else:
                start, end, exact = item["start"], item["end"], item["exact"]
                text = block["text"]
                if not (0 <= start < end <= len(text) and text[start:end] == exact and
                        text[:start].endswith(item["prefix"]) and text[end:].startswith(item["suffix"])):
                    raise ValueError("text or contextual selector differs")
                if "first_line" in block and (item.get("start_line"), item.get("end_line")) != (
                        block["first_line"] + text.count("\n", 0, start),
                        block["first_line"] + text.count("\n", 0, end)):
                    raise ValueError("original line coordinates differ")
                checks += int(identifier not in seen)
            seen.add(identifier)
        except Exception as exc:
            errors.append({"at": identifier, "file": item.get("file"), "error": str(exc)})

    for item in ledger.get("sources", []):
        try:
            source(item["file"], item["sha256"], item["view"], item["extractor_version"])
            for anchor in item.get("anchors", {}).values():
                witness(anchor)
        except Exception as exc:
            errors.append({"at": item.get("id"), "file": item.get("file"), "error": str(exc)})
    for item in ledger.get("evidence", []):
        witness(item)
    table_checks, tables = 0, set()
    for claim in ledger.get("findings", ledger.get("claims", [])):
        for item in claim.get("evidence", []):
            witness(item)
        table = claim.get("table_selection")
        if table and table.get("id") not in tables:
            try:
                doc = source(table["file"], table["source_sha256"], table["view"], table["extractor_version"])
                if rates(doc, table["selector"]) != table:
                    raise ValueError("table selection, coordinates or recomputed values differ")
                tables.add(table["id"])
                table_checks += 1
            except Exception as exc:
                errors.append({"at": table.get("id"), "error": str(exc)})
    return {"sources_reopened": len(files), "text_anchors_verified": checks, "table_selections_verified": table_checks,
            "visual_anchors_pending": visual, "errors": errors}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--root", required=True, type=Path)
    args = parser.parse_args()
    print_result = replay(load(args.ledger), args.root)
    print(encode(print_result))
    return bool(print_result["errors"])


if __name__ == "__main__":
    sys.exit(main())
