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
    if name.endswith(","):
        return {"literal":name[:-1].strip()}
    if "," in name:
        parts=[part.strip() for part in name.split(",")]
        if len(parts)==3 and all(parts):
            return {"family":parts[0],"suffix":parts[1],"given":parts[2]}
        family, given = name.split(",", 1)
        return {"family": family.strip(), "given": given.strip()}
    if re.search(r"[\u3400-\u9fff]", name) or re.search(r"\b(group|team|collaboration|consortium)\b", name, re.I):
        return {"literal": name}
    parts = name.rsplit(" ", 1)
    return {"given": parts[0], "family": parts[1]} if len(parts) == 2 else {"literal": name}


def bib_names(value):
    depth=0
    start=0
    for m in re.finditer(r"\\.|[{}]|\s+and\s+",value,re.I):
        token=m[0]
        if token=="{":
            depth+=1
        elif token=="}":
            depth-=1
        elif not depth and token.strip().lower()=="and":
            yield value[start:m.start()].strip()
            start=m.end()
    if value[start:].strip():
        yield value[start:].strip()

def bib_entries(src):
    # Parse balanced values rather than splitting on commas or line breaks.
    pos = 0
    symbols = {m.lower():m for m in ("Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec")}
    while src[pos:].strip():
        head = re.search(r"@(\w+)\s*([{(])", src[pos:])
        if not head:
            if not pos:
                raise ValueError("no BibTeX records")
            break
        kind, opening = head.groups()
        closing = "}" if opening == "{" else ")"
        pos += head.end()
        if kind.lower() in ("preamble","comment"):
            level=1
            while pos<len(src) and level:
                ch=src[pos]
                pos+=1
                if ch=="\\":
                    pos+=1
                else:
                    level+=(ch==opening)-(ch==closing)
            if level:
                raise ValueError("unclosed BibTeX directive")
            continue
        key="@string"
        if kind.lower()!="string":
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
            parts=[]
            while True:
                value,pos = bib_value(src,pos,symbols,key)
                parts.append(value)
                join=re.match(r"\s*#\s*",src[pos:])
                if not join:
                    break
                pos+=join.end()
            fields[tag[1].lower()] = "".join(parts)
        if kind.lower()=="string":
            symbols.update(fields)
        else:
            yield key, kind.lower(), fields

def bib_value(src,pos,symbols,key):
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
        raw = re.match(r"[\w:.-]+", src[pos:])
        if not raw or (not raw[0].isdigit() and raw[0].lower() not in symbols):
            raise ValueError("unexpanded BibTeX symbol in " + key)
        value = symbols.get(raw[0].lower(),raw[0])
        pos += raw.end()
    return value,pos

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
            obj=obj.get("message",obj)
            if isinstance(obj,dict):
                obj=obj.get("items",obj)
        for i, row in enumerate(obj if isinstance(obj, list) else [obj], 1):
            item = dict(row)
            if not (item.get("title") or item.get("DOI") or item.get("author")):
                raise ValueError("JSON object has no bibliographic fields")
            if not item.get("issued"):
                for date in ("published","published-print","published-online"):
                    if isinstance(item.get(date),dict) and item[date].get("date-parts"):
                        item["issued"]=item[date]
                        break
            key = str(item.pop("id", i))
            item["type"] = TYPES.get(item.get("type"), item.get("type", "document"))
            for f in ("title", "container-title"):
                if isinstance(item.get(f), list):
                    item[f] = " / ".join(item[f])
            if "author" in item:
                item["author"] = [({"literal": a["name"]} if a.get("name") else
                                   {k:v for k,v in a.items() if k in ("literal","family","given","suffix","non-dropping-particle")})
                                  for a in item["author"]]
            if item.get("article-number") and not item.get("number") and item.get("type")=="article-journal":
                item["number"] = item["article-number"]
            yield key, item
    elif fmt in ("xml","endnote-xml","pubmed"):
        from xml.etree import ElementTree as ET
        tree=ET.fromstring(src)
        nodes=tree.findall(".//PubmedArticle")
        if nodes:
            for index,node in enumerate(nodes,1):
                article=node.find(".//Article")
                def val(path):
                    found=article.find(path)
                    return "".join(found.itertext()).strip() if found is not None else ""
                fields={"title":val("ArticleTitle"),"container-title":val("Journal/Title"),"volume":val("Journal/JournalIssue/Volume"),
                        "issue":val("Journal/JournalIssue/Issue"),"year":val("Journal/JournalIssue/PubDate/Year") or val("Journal/JournalIssue/PubDate/MedlineDate"),
                        "page":val("Pagination/MedlinePgn"),"DOI":node.findtext(".//ArticleId[@IdType='doi']","")}
                authors=[{"literal":a.findtext("CollectiveName")} if a.findtext("CollectiveName") else
                         {"family":a.findtext("LastName",""),"given":a.findtext("ForeName") or a.findtext("Initials","")} for a in article.findall("AuthorList/Author")]
                row=flat_record("journal",fields,[])
                row["author"]=authors
                yield node.findtext(".//PMID") or str(index),row
        else:
            for index,node in enumerate(tree.findall(".//record"),1):
                def val(path):
                    found=node.find(path)
                    return "".join(found.itertext()).strip() if found is not None else ""
                typ=node.find("ref-type")
                fields={k:val(v) for k,v in {"title":"titles/title","container-title":"titles/secondary-title",
                        "year":"dates/year","DOI":"electronic-resource-num","volume":"volume","issue":"number",
                        "page":"pages","publisher":"publisher","URL":"urls/related-urls/url"}.items()}
                authors=["".join(a.itertext()).strip() for a in node.findall("contributors/authors/author")]
                yield val("rec-number") or str(index),flat_record(typ.get("name","document") if typ is not None else "document",fields,authors)
    elif fmt == "bib":
        for key, kind, data in bib_entries(src):
            def clean(s):
                return s.replace(r"\&", "&").replace("{", "").replace("}", "").replace("--", "-")
            mapping = {"title":"title","journal":"container-title","booktitle":"container-title","year":"year","doi":"DOI",
                       "volume":"volume","number":"issue","pages":"page","url":"URL","publisher":"publisher",
                       "address":"publisher-place","edition":"edition","language":"language","isbn":"ISBN","eid":"number"}
            fields = {v: clean(data[k]) for k,v in mapping.items() if k in data}
            row=flat_record(kind,fields,[])
            parsed=[{"literal":clean(n[1:-1])} if n.startswith("{") and n.endswith("}") else author(clean(n))
                    for n in bib_names(data.get("author",""))]
            if parsed:
                row["author"]=parsed
            if data.get("editor"):
                row["editor"]=[{"literal":clean(n[1:-1])} if n.startswith("{") and n.endswith("}") else author(clean(n))
                               for n in bib_names(data["editor"])]
            yield key,row
    elif fmt in ("ris","enw"):
        for n, fields in enumerate(tagged(src, fmt), 1):
            def first(*keys):
                return next((fields[k][0] for k in keys if fields.get(k)), "")
            mapping = {"title":("TI","T1","T"),"container-title":("JO","JF","T2","JA","J","B"),
                       "DOI":("DO","R"),"year":("PY","Y1","D"),"page":("SP","P"),"end":("EP",),
                       "volume":("VL","V"),"issue":("IS","N"),"URL":("UR","U"),"publisher":("PB","I"),
                       "publisher-place":("CY","C"),"language":("LA","G"),"number":("C7",),"edition":("ET","7"),"ISBN":("SN","@")}
            row=flat_record(first("TY","0"), {k:first(*v) for k,v in mapping.items()}, fields.get("AU",fields.get("A1",fields.get("A",[]))))
            editors=fields.get("ED") or fields.get("A2") or fields.get("E")
            if editors:
                row["editor"]=[author(n) for n in editors]
            yield first("ID","F") or str(n), row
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
    from field_evidence import descriptors
    import hashlib
    items, origins = {}, {}
    for spec in specs:
        path = base / spec["file"]
        count = 0
        data=path.read_bytes()
        sha=hashlib.sha256(data).hexdigest()
        raw=data.decode(spec.get("encoding","utf-8-sig"))
        fmt=spec.get("format",path.suffix[1:].lower())
        rows=list(records(raw,fmt))
        locations=list(descriptors(raw,fmt,rows))
        if len(rows)!=len(locations):
            raise ValueError("field index lost a record in "+spec["file"])
        for count, ((key,row),loc) in enumerate(zip(rows,locations),1):
            ref = spec["ns"] + "/" + key
            if ref in items:
                raise ValueError("nonunique source key: " + ref)
            row["id"] = ref
            if row.get("DOI"):
                row["DOI"] = doi(row["DOI"])
            items[ref] = row
            origins[ref] = {"file":spec["file"],"sha256":sha,"format":fmt,"encoding":spec.get("encoding","utf-8-sig"),
                            "record":count,"original_key":key,"field_locations":{
                 f:dict(locator=l,raw=r,value=row[f]) for f,(l,r) in loc.items() if f in row}}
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
