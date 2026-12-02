"""Build an exact, source-scoped index from actual JSON or JATS input."""
import argparse
import hashlib
import json
import sys
from pathlib import Path
import xml.etree.ElementTree as ET


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, obj):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def require(test, message):
    if not test:
        raise ValueError(message)


def pointer(obj, ptr):
    if ptr == "":
        return obj
    require(isinstance(ptr, str) and ptr.startswith("/"), f"Invalid JSON pointer {ptr!r}")
    for step in ptr[1:].split("/"):
        step = step.replace("~1", "/").replace("~0", "~")
        obj = obj[int(step)] if isinstance(obj, list) else obj[step]
    return obj


def show_shape(obj, path="", depth=0):
    if isinstance(obj, dict):
        print(path or "/", "keys", list(obj)[:60])
        if depth < 4:
            for k, v in obj.items():
                if isinstance(v, (dict, list)):
                    show_shape(v, path + "/" + k.replace("~", "~0").replace("/", "~1"), depth + 1)
    elif isinstance(obj, list):
        print(path or "/", "length", len(obj))
        if depth < 5 and obj:
            show_shape(obj[0], path + "/0", depth + 1)
    else:
        print(path, repr(obj)[:140])


def rows_for(path, spec):
    if spec.get("format") == "jats":
        root = ET.parse(path).getroot()
        xpath = spec.get("missing_id") == "xpath"
        def visit(elem, locator):
            if elem.tag.split("}")[-1] == "p" and (elem.get("id") or xpath):
                body = "".join(elem.itertext())
                if body.strip():
                    yield elem.get("id") or locator, body, locator
            counts = {}
            for child in elem:
                counts[child.tag] = counts.get(child.tag, 0) + 1
                name = child.tag
                if name.startswith("{"):
                    ns, local = name[1:].split("}", 1)
                    name = f"*[local-name()='{local}' and namespace-uri()='{ns}']"
                yield from visit(child, f"{locator}/{name}[{counts[child.tag]}]")
        if root.tag.startswith("{"):
            ns, local = root.tag[1:].split("}", 1)
            root_name = f"*[local-name()='{local}' and namespace-uri()='{ns}']"
        else:
            root_name = root.tag
        yield from visit(root, "/" + root_name)
        return
    rows = pointer(read(path), spec["rows"])
    require(isinstance(rows, (dict, list)), f"{path} {spec['rows']} should select an array/object")
    items = rows.items() if isinstance(rows, dict) else enumerate(rows)
    for k, row in items:
        if any(pointer(row, p) != v for p, v in spec.get("where", {}).items()):
            continue
        pid = k if spec["id"] == "@key" and isinstance(rows, dict) else pointer(row, spec["id"])
        locator = spec["rows"] + "/" + str(k).replace("~", "~0").replace("/", "~1")
        yield pid, pointer(row, spec["text"]), locator


def index(root, mapping):
    result = {"sources": {}, "paragraphs": []}
    seen = {}
    location_owners = {}
    doi_owners = {}
    for spec in mapping["sources"]:
        sid = spec["source_id"]
        require(isinstance(sid, str) and sid.strip(), "Missing source_id")
        path = (Path(root) / spec["file"]).resolve()
        require(path.is_relative_to(Path(root).resolve()), f"File outside input root: {path}")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if spec.get("file_sha256"):
            require(digest.lower() == spec["file_sha256"].lower(), f"{path}: mismatched file hash")
        meta = {k: spec[k] for k in ("doi", "title", "authors", "license") if k in spec}
        if meta.get("doi"):
            doi = meta["doi"].strip().casefold().removeprefix("https://doi.org/").removeprefix("doi:").strip()
            require(doi_owners.setdefault(doi, sid) == sid, f"One DOI assigned to multiple sources: {doi}")
        existing = result["sources"].setdefault(sid, {**meta, "files": []})
        require(all(existing.get(k) == v for k, v in meta.items()), f"{sid}: metadata conflict")
        existing["files"].append({"path": spec["file"], "sha256": digest})
        count = 0
        for pid, body, locator in rows_for(path, spec):
            require(location_owners.setdefault((digest, locator), sid) == sid,
                    f"{path} {locator}: same original location assigned to two papers; verify source grouping")
            require(isinstance(pid, (str, int)) and str(pid).strip() and isinstance(body, str)
                    and body.strip(), f"{path} {locator}: paragraph id/text missing")
            key = (sid, str(pid))
            if key in seen:
                require(seen[key] == body, f"{key}: different texts share an id; inspect source versions")
            else:
                result["paragraphs"].append(dict(source_id=sid, paragraph_id=str(pid), text=body,
                                                 file=spec["file"], locator=locator))
                seen[key] = body
            count += 1
        require(count, f"No matching original paragraphs: {sid} {path}")
    for item in mapping.get("unavailable_sources", []):
        sid = item["source_id"]
        require(isinstance(sid, str) and sid and sid not in result["sources"] and item.get("reason"),
                f"Invalid missing-source declaration: {sid}")
        result["sources"][sid] = {**item, "status": "unavailable", "files": []}
    require(seen, "No indexed material")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    inspect = sub.add_parser("inspect")
    inspect.add_argument("json_file")
    build = sub.add_parser("index")
    for key in ("root", "mapping", "output"):
        build.add_argument(key)
    args = parser.parse_args()
    if args.cmd == "inspect":
        show_shape(read(args.json_file))
    else:
        obj = index(args.root, read(args.mapping))
        save(args.output, obj)
        print("indexed", len(obj["sources"]), "sources;", len(obj["paragraphs"]), "paragraphs")


if __name__ == "__main__":
    try:
        main()
    except (OSError, KeyError, IndexError, TypeError, ValueError, ET.ParseError) as exc:
        sys.exit(f"source index: {type(exc).__name__}: {exc}")
