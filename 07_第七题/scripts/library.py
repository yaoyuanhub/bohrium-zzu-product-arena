"""Read exchange formats into CSL-JSON, retaining stable file/record addresses."""
import json
import re
import unicodedata
from pathlib import Path
from urllib.parse import unquote

TYPES = {"jour": "article-journal", "journal": "article-journal", "article": "article-journal",
         "journal article": "article-journal", "journal-article": "article-journal",
         "book": "book", "chap": "chapter", "incollection": "chapter", "book-chapter": "chapter",
         "conf": "paper-conference", "cpaper": "paper-conference", "conference paper": "paper-conference",
         "inproceedings": "paper-conference", "proceedings-article": "paper-conference",
         "thes": "thesis", "phdthesis": "thesis", "rprt": "report", "techreport": "report",
         "elec": "webpage", "online": "webpage", "posted-content": "manuscript"}

def doi(value):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", unquote(str(value)).strip(), flags=re.I).lower()

def norm(value):
    return "".join(c for c in unicodedata.normalize("NFKC", str(value)).casefold() if c.isalnum())

def author(name):
    name = name.strip()
    if "," in name:
        family, given = name.split(",", 1)
        return {"family": family.strip(), "given": given.strip()}
    if re.search(r"[\u3400-\u9fff]", name) or re.search(r"\b(group|team|collaboration|consortium)\b", name, re.I):
        return {"literal": name}
    parts = name.rsplit(" ", 1)
    return {"given": parts[0], "family": parts[1]} if len(parts) == 2 else {"literal": name}

def bib_entries(src):
    # Parse balanced values rather than splitting on commas or line breaks.
    pos = 0
    while src[pos:].strip():
        head = re.search(r"@(\w+)\s*([{(])", src[pos:])
        if not head:
            if not pos:
                raise ValueError("no BibTeX records")
            break
        kind, opening = head.groups()
        closing = "}" if opening == "{" else ")"
        pos += head.end()
        if kind.lower() in ("string", "preamble","comment"):
            raise ValueError("BibTeX directives require expansion before import")
        ident = re.match(r"\s*([^\s,]+)\s*,", src[pos:])
        if not ident:
            raise ValueError("missing BibTeX key")
        key = ident[1]
        pos += ident.end()
        fields = {}
        while True:
            skip = re.match(r"[\s,]*", src[pos:])
            pos += skip.end()
            if src[pos:pos+1] == closing:
                pos += 1
                break
            tag = re.match(r"([\w-]+)\s*=\s*", src[pos:])
            if not tag:
                raise ValueError("invalid field or unresolved macro in " + key)
            pos += tag.end()
            delimiter = src[pos:pos+1]
            if delimiter in ('"', '{'):
                pos += 1
                start, depth = pos, 0
                while pos < len(src):
                    ch = src[pos]
                    if ch == "\\":
                        pos += 2
                        continue
                    if depth == 0 and ch == ('"' if delimiter == '"' else '}'):
                        break
                    depth += (ch == "{") - (ch == "}")
                    pos += 1
                if pos >= len(src):
                    raise ValueError("unclosed value in " + key)
                value = src[start:pos]
                pos += 1
            else:
                raw = re.match(r"\d+\b", src[pos:])
                if not raw:
                    raise ValueError("unexpanded BibTeX symbol in " + key)
                value = raw[0]
                pos += raw.end()
            fields[tag[1].lower()] = value
        yield key, kind.lower(), fields

def tagged(src, kind):
    current, last = {}, None
    for line in src.splitlines() + [""]:
        match = re.match(r"^([A-Z0-9]{2})  -\s?(.*)$", line) if kind == "ris" else re.match(r"^%([A-Za-z0-9@+])\s+(.*)$", line)
        if match:
            tag, value = match.groups()
            if tag in ("TY", "0") and current:
                yield current
                current = {}
            if tag == "ER":
                if current:
                    yield current
                current, last = {}, None
            else:
                current.setdefault(tag, []).append(value.strip())
                last = tag
        elif line.strip() and current and last:
            current[last][-1] += " " + line.strip()
    if current:
        yield current

def flat_record(kind, fields, names):
    row = {"type": TYPES.get(kind.lower(), kind or "document")}
    for field, value in fields.items():
        if value and field not in ("year", "end"):
            row[field] = value
    year = re.search(r"(?<!\d)(\d{4})(?!\d)", fields.get("year", ""))
    if year:
        row["issued"] = {"date-parts": [[int(year[1])]]}
    if names:
        row["author"] = [author(n) for n in names if n.strip()]
    if fields.get("end") and fields.get("page") and fields["page"] != fields["end"]:
        row["page"] = fields["page"] + "-" + fields["end"]
    return row

def records(src, fmt):
    if fmt == "json":
        obj = json.loads(src)
        if isinstance(obj, dict):
            obj = obj.get("items", obj.get("message", obj))
        for i, row in enumerate(obj if isinstance(obj, list) else [obj], 1):
            item = dict(row)
            key = str(item.pop("id", i))
            item["type"] = TYPES.get(item.get("type"), item.get("type", "document"))
            for f in ("title", "container-title"):
                if isinstance(item.get(f), list):
                    item[f] = " / ".join(item[f])
            if "author" in item:
                item["author"] = [({"literal": a["name"]} if a.get("name") else
                                   {k:v for k,v in a.items() if k in ("literal","family","given","suffix","non-dropping-particle")})
                                  for a in item["author"]]
            if item.get("article-number") and not item.get("page"):
                item["number"] = item["article-number"]
            yield key, item
    elif fmt == "bib":
        for key, kind, data in bib_entries(src):
            def clean(s):
                return s.replace(r"\&", "&").replace("{", "").replace("}", "").replace("--", "-")
            mapping = {"title":"title","journal":"container-title","booktitle":"container-title","year":"year","doi":"DOI",
                       "volume":"volume","number":"issue","pages":"page","url":"URL","publisher":"publisher",
                       "address":"publisher-place","edition":"edition","language":"language","isbn":"ISBN"}
            fields = {v: clean(data[k]) for k,v in mapping.items() if k in data}
            names = [clean(n) for n in re.split(r"\s+and\s+", data.get("author",""))]
            yield key, flat_record(kind, fields, names)
    elif fmt in ("ris","enw"):
        for n, fields in enumerate(tagged(src, fmt), 1):
            def first(*keys):
                return next((fields[k][0] for k in keys if fields.get(k)), "")
            mapping = {"title":("TI","T1","T"),"container-title":("JO","JF","T2","JA","J","B"),
                       "DOI":("DO","R"),"year":("PY","Y1","D"),"page":("SP","P"),"end":("EP",),
                       "volume":("VL","V"),"issue":("IS","N"),"URL":("UR","U"),"publisher":("PB","I"),
                       "publisher-place":("CY","C"),"language":("LA","G")}
            yield first("ID","F") or str(n), flat_record(first("TY","0"), {k:first(*v) for k,v in mapping.items()}, fields.get("AU",fields.get("A1",fields.get("A",[]))))
    elif fmt in ("refworks", "cnki"):
        current = {}
        rows = []
        for line in src.splitlines():
            match = re.match(r"^([A-Z][A-Z0-9])\s+(.+)$", line)
            if not match:
                continue
            tag, val = match.groups()
            if tag == "RT" and current:
                rows.append(current)
                current = {}
            current.setdefault(tag, []).append(val.strip())
        if current:
            rows.append(current)
        for n, row in enumerate(rows, 1):
            if not row.get("RT") or not row.get("T1"):
                raise ValueError("CNKI RefWorks record missing RT/T1; inspect raw export")
            tags = {"T1":"title","JF":"container-title","YR":"year","VO":"volume","IS":"issue",
                    "SP":"page","OP":"end","DO":"DOI","UL":"URL","PB":"publisher","LA":"language"}
            fields = {v:row[k][0] for k,v in tags.items() if k in row}
            names = [name.strip() for line in row.get("A1",[]) for name in re.split(r"[;；]",line)]
            yield str(n), flat_record(row["RT"][0],fields,names)
    else:
        raise ValueError("Use CSL JSON, BibTeX, RIS or EndNote tagged text; transcribe other formats with source locators")

def load_library(specs, base):
    items, origins = {}, {}
    for spec in specs:
        path = base / spec["file"]
        count = 0
        for count, (key, row) in enumerate(records(path.read_text(encoding=spec.get("encoding","utf-8-sig")),
                                                  spec.get("format",path.suffix[1:].lower())), 1):
            ref = spec["ns"] + "/" + key
            if ref in items:
                raise ValueError("nonunique source key: " + ref)
            row["id"] = ref
            if row.get("DOI"):
                row["DOI"] = doi(row["DOI"])
            items[ref] = row
            origins[ref] = {"file":spec["file"], "record":count, "original_key":key}
        if not count:
            raise ValueError("empty or unrecognized library: " + spec["file"])
    return items, origins

if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Inspect actual source keys and normalized metadata before authoring edits.")
    parser.add_argument("file", type=Path)
    parser.add_argument("--format")
    parser.add_argument("--encoding", default="utf-8-sig")
    parser.add_argument("--ns", default="lib")
    args = parser.parse_args()
    rows, locators = load_library([{"file":args.file.name,"ns":args.ns,"format":args.format or args.file.suffix[1:],
                                    "encoding":args.encoding}],args.file.parent)
    keys = ("id","type","title","author","issued","container-title","volume","issue","page","number","DOI","language")
    print(json.dumps([{k:row[k] for k in keys if k in row} for row in rows.values()],ensure_ascii=False,indent=2))
