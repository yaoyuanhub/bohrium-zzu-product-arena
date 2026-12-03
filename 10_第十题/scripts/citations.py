"""Narrow audit of a requested cite call, ordinary project BibTeX metadata and a compiled item."""
import re

from tex_source import compact, group, visible


def bib_entries(raw, key):
    for head in re.finditer(r"(?im)^\s*@[\w-]+\s*\{\s*" + re.escape(key) + r"\s*,", raw):
        start = raw.index("{", head.start())
        entry, _ = group(raw, start)
        if entry is None:
            continue
        fields, i = {}, entry.find(",") + 1
        while i < len(entry):
            field = re.match(r"\s*,?\s*([\w-]+)\s*=\s*", entry[i:])
            if not field:
                break
            field_name = field[1].lower()
            i += field.end()
            if entry[i:i+1] == "{":
                value, i = group(entry, i)
            else:
                val = re.match(r'"((?:\\.|[^"\\])*)"|([0-9]+)(?=\s*(?:,|$))', entry[i:])
                if not val:
                    break
                value = val[1] if val[1] is not None else val[2]
                i += val.end()
            if value is None or entry[i:].lstrip().startswith("#"):
                break
            fields[field_name] = compact(value)
        yield raw.count("\n", 0, head.start()) + 1, fields


def check(spec, interface, databases, bbl_paths, project):
    key = spec["key"]
    wanted = spec["metadata"]
    if not isinstance(wanted, dict) or not wanted or not all(isinstance(v, str) and v for v in wanted.values()):
        raise ValueError("Provide exact ordinary BibTeX fields for citation " + key)
    cue = spec.get("call_contains", "")
    entries, calls, printed = [], [], []
    for db in databases:
        if not db.is_file():
            continue
        for line, fields in bib_entries(db.read_bytes().decode("utf-8", "replace"), key):
            entries.append({"file": db.relative_to(project).as_posix(), "line": line,
                            "fields": {field: fields.get(field.lower()) for field in wanted}})
    command = re.compile(r"\\(?:[a-zA-Z]*cite[a-zA-Z]*|Cite[a-zA-Z]*)\*?(?![a-zA-Z])")
    for name in interface["loaded_tex"]:
        if spec.get("call_file") and name != spec["call_file"]:
            continue
        raw = visible((project / name).read_bytes().decode("utf-8", "replace"))
        for tok in command.finditer(raw):
            if tok.group().rstrip("*").lower() == r"\nocite":
                continue
            pos = tok.end()
            for _ in range(2):
                _, pos = group(raw, pos, "[", "]")
            keys, end = group(raw, pos)
            if keys is None or key not in {k.strip() for k in keys.split(",")}:
                continue
            line_start, line_end = raw.rfind("\n", 0, tok.start()) + 1, raw.find("\n", end)
            line = compact(raw[line_start:line_end if line_end >= 0 else len(raw)])
            if cue in line:
                calls.append({"file": name, "line": raw.count("\n", 0, tok.start())+1, "text": line})
    item = re.compile(r"\\(?:bibitem|entry)(?![A-Za-z])")
    for path in bbl_paths:
        raw = visible(path.read_bytes().decode("utf-8", "replace"))
        for tok in item.finditer(raw):
            _, pos = group(raw, tok.end(), "[", "]")
            printed_key, _ = group(raw, pos)
            if printed_key == key:
                printed.append(path.relative_to(project).as_posix())
                break
    status = "review"
    if len(entries) == 1 and all(v is not None for v in entries[0]["fields"].values()) and printed and calls:
        status = "match" if entries[0]["fields"] == wanted else "mismatch"
    return {"type": "citation", "key": key, "status": status, "expected": spec, "entries": entries,
            "calls": calls, "bibliographies": printed, "scope": "identity/call only; verify scientific support in original"}
