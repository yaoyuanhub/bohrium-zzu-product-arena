"""Bibliographic input with record-level and field-level coordinates."""
import re
from urllib.parse import unquote
from xml.etree import ElementTree as ET

from common import Problem, inside, load, norm, pointer, sha, source_id

DOI = re.compile(r"10\.\d{4,9}/[-._;()/:+%A-Za-z0-9]+", re.I)
TYPES = {"article": "article-journal", "journal-article": "article-journal",
         "inproceedings": "paper-conference", "proceedings-article": "paper-conference",
         "incollection": "chapter", "book-chapter": "chapter", "techreport": "report",
         "unpublished": "manuscript", "posted-content": "manuscript", "misc": "document",
         "other": "document"}
BIB = {"journal": "container-title", "journaltitle": "container-title", "booktitle": "container-title",
       "number": "issue", "eid": "article-number", "pages": "page", "doi": "DOI", "url": "URL",
       "isbn": "ISBN", "address": "publisher-place", "location": "publisher-place",
       "year": "issued", "date": "issued"}
RIS = {"TI": "title", "T1": "title", "AU": "author", "A1": "author", "ED": "editor",
       "A2": "editor", "JO": "container-title", "JT": "container-title", "T2": "container-title",
       "JA": "container-title-short", "PY": "issued", "Y1": "issued", "VL": "volume",
       "IS": "issue", "SP": "page", "EP": "page", "C7": "article-number", "DO": "DOI",
       "PB": "publisher", "CY": "publisher-place", "UR": "URL", "SN": "ISBN", "LA": "language",
       "%T": "title", "%A": "author", "%E": "editor", "%J": "container-title", "%D": "issued",
       "%V": "volume", "%N": "issue", "%P": "page", "%R": "DOI", "%I": "publisher",
       "%C": "publisher-place", "%U": "URL", "%@": "ISBN", "%B": "container-title",
       "YR": "issued", "JF": "container-title", "VO": "volume", "OP": "page"}
RIS_TYPES = {"JOUR": "article-journal", "JFULL": "article-journal", "Journal Article": "article-journal",
             "BOOK": "book", "Book": "book", "CHAP": "chapter", "Book Section": "chapter",
             "CPAPER": "paper-conference", "CONF": "paper-conference", "Conference Proceedings": "paper-conference",
             "RPRT": "report", "Report": "report", "THES": "thesis", "Thesis": "thesis",
             "UNPB": "manuscript", "GEN": "document"}
FIELDS = set("type title author editor issued published-online published-print container-title container-title-short volume issue page number article-number DOI publisher publisher-place edition language URL ISBN URL accessed original-title status version".split())


def doi(value):
    value = unquote(re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", str(value).strip(), flags=re.I)).casefold()
    return value if DOI.fullmatch(value) else None


def split_outer(text, separator):
    begin = depth = 0
    for match in re.finditer(r"\\.|[{}]|" + separator, text, re.I):
        token = match.group()
        if token == "{":
            depth += 1
        elif token == "}":
            depth -= 1
        elif not depth and not token.startswith("\\"):
            yield text[begin:match.start()]
            begin = match.end()
    yield text[begin:]


def person(raw, bib=False):
    name = raw.strip()
    if name.startswith("{") and name.endswith("}"):
        return {"literal": name[1:-1]}
    parts = [part.strip() for part in split_outer(name, ",")]
    if len(parts) >= 2:
        rest = {"family": parts[0], "given": parts[-1]}
        if len(parts) >= 3:
            rest["suffix"] = parts[1]
        if bib:
            words = rest["family"].split()
            particle = 0
            while particle + 1 < len(words) and words[particle][0].islower():
                particle += 1
            if particle:
                rest["non-dropping-particle"] = " ".join(words[:particle])
                rest["family"] = " ".join(words[particle:])
        return {k: v for k, v in rest.items() if v}
    if bib and " " in name:
        parts = name.split()
        particle = len(parts)-1
        while particle and parts[particle-1][0].islower():
            particle -= 1
        value = {"family": parts[-1]}
        if particle:
            value["given"] = " ".join(parts[:particle])
        if particle < len(parts)-1:
            value["non-dropping-particle"] = " ".join(parts[particle:-1])
        return value
    return {"literal": name}


class BibReader:
    def __init__(self, text):
        self.text, self.pos = text, 0
        self.macros = {m.casefold(): m for m in "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()}
        self.key = ""

    def gap(self):
        match = re.compile(r"(?:\s|%[^\n]*)*").match(self.text, self.pos)
        self.pos = match.end()

    def peek(self):
        self.gap()
        return self.text[self.pos:self.pos+1]

    def take(self, token):
        if self.peek() != token:
            raise Problem(f"BibTeX record {self.key!r}, offset {self.pos}: expected {token!r}")
        self.pos += 1

    def enclosed(self, left, right):
        self.take(left)
        start = self.pos
        depth = 0
        while self.pos < len(self.text):
            char = self.text[self.pos]
            if char == "\\":
                self.pos += 2
                continue
            if char == right and depth == 0:
                value = self.text[start:self.pos]
                self.pos += 1
                return value
            if char == "{":
                depth += 1
            if char == "}":
                depth -= 1
            self.pos += 1
        raise Problem(f"Unterminated BibTeX value in {self.key!r}")

    def word(self, pattern):
        self.gap()
        match = re.compile(pattern).match(self.text, self.pos)
        if not match:
            raise Problem(f"Malformed BibTeX record {self.key!r} at {self.pos}")
        self.pos = match.end()
        return match.group()

    def value(self):
        parts = []
        while True:
            char = self.peek()
            if char in ('{', '"'):
                parts.append(self.enclosed(char, '}' if char == '{' else '"'))
            else:
                word = self.word(r"[\w:./+-]+")
                if word.isdecimal():
                    parts.append(word)
                elif word.casefold() in self.macros:
                    parts.append(self.macros[word.casefold()])
                else:
                    raise Problem(f"Unknown BibTeX macro {word!r} in {self.key!r}")
            if self.peek() != "#":
                return "".join(parts)
            self.pos += 1

    def records(self):
        while self.peek():
            match = re.compile(r"@([a-z]+)\s*([({])", re.I).search(self.text, self.pos)
            if not match:
                return
            kind, opening = match.group(1).casefold(), match.group(2)
            closing = "}" if opening == "{" else ")"
            self.pos = match.end() - 1
            if kind == "comment":
                self.enclosed(opening, closing)
                continue
            self.pos += 1
            if kind == "preamble":
                self.value()
                self.take(closing)
                continue
            if kind == "string":
                self.key = "@string"
                name = self.word(r"[\w:-]+").casefold()
                self.take("=")
                self.macros[name] = self.value()
                if self.peek() == ",":
                    self.pos += 1
                self.take(closing)
                continue
            self.key = self.word(r"[^\s,{}()]+")
            fields = [("type", kind, kind, {"key": self.key, "field": "@type"})]
            self.take(",")
            seen = set()
            while self.peek() != closing:
                field = self.word(r"[\w-]+").casefold()
                if field in seen:
                    raise Problem(f"Repeated BibTeX field {self.key}/{field}")
                seen.add(field)
                self.take("=")
                self.gap()
                start = self.pos
                value = self.value()
                fields.append((BIB.get(field, field), self.text[start:self.pos].strip(), value,
                               {"key": self.key, "field": field}))
                if self.peek() != closing:
                    self.take(",")
            self.take(closing)
            yield self.key, fields


def tagged(text, fmt):
    tags = []
    for line in text.splitlines():
        match = re.match(r"^(%[^\s])\s+(.*)$" if fmt == "endnote" else r"^([A-Z][A-Z0-9])\s*(?:-\s*|\s+)(.*)$", line)
        if match:
            tag, value = match.groups()
            if tag in {"TY", "%0", "RT"} and tags:
                yield tags
                tags = []
            if tag == "ER":
                if tags:
                    yield tags
                tags = []
            else:
                tags.append((tag, value))
        elif line.strip() and tags:
            tag, value = tags[-1]
            tags[-1] = (tag, value + "\n" + line.strip())
    if tags:
        yield tags


def tagged_records(text, fmt):
    for index, tags in enumerate(tagged(text, fmt), 1):
        key = next((value for tag, value in tags if tag in {"ID", "%F", "SR"}), str(index))
        counts, fields = {}, []
        for tag, value in tags:
            counts[tag] = counts.get(tag, 0) + 1
            field = "type" if tag in {"TY", "%0", "RT"} else RIS.get(tag)
            if field:
                fields.append((field, value, value, {"record": index, "tag": tag, "occurrence": counts[tag]}))
        yield key, fields


def json_records(data):
    base = []
    if isinstance(data, dict) and "message" in data:
        data, base = data["message"], ["message"]
    for key in ("items", "references"):
        if isinstance(data, dict) and isinstance(data.get(key), list):
            data, base = data[key], base + [key]
            break
    entries = enumerate(data) if isinstance(data, list) else [(None, data)]
    for index, row in entries:
        if not isinstance(row, dict) or not (row.get("title") or row.get("DOI")):
            raise Problem("Expected a CSL/Crossref bibliographic record")
        levels = base if index is None else base + [index]
        fields = [(field, value, value[0] if field in {"title", "container-title", "ISBN"} and isinstance(value, list) and value else value,
                   pointer(levels + [field])) for field, value in row.items() if field in FIELDS]
        yield str(row.get("id", 1 if index is None else index + 1)), fields


def xml_records(text):
    root = ET.fromstring(text)
    for e in root.iter():
        e.tag = e.tag.rsplit("}", 1)[-1]
    records = [root] if root.tag in {"PubmedArticle", "record"} else root.findall(".//PubmedArticle") or root.findall(".//record")
    if not records:
        raise Problem("Unrecognized bibliographic XML")
    patterns = {
        "title": ("MedlineCitation/Article/ArticleTitle", "titles/title"),
        "container-title": ("MedlineCitation/Article/Journal/Title", "titles/secondary-title"),
        "volume": ("MedlineCitation/Article/Journal/JournalIssue/Volume", "volume"),
        "issue": ("MedlineCitation/Article/Journal/JournalIssue/Issue", "number"),
        "page": ("MedlineCitation/Article/Pagination/MedlinePgn", "pages"),
        "DOI": ("PubmedData/ArticleIdList/ArticleId[@IdType='doi']", "electronic-resource-num"),
        "issued": ("MedlineCitation/Article/Journal/JournalIssue/PubDate/Year", "dates/year"),
        "type": ("ref-type",), "publisher": ("publisher",)
    }
    for index, row in enumerate(records, 1):
        key = row.findtext("MedlineCitation/PMID") or row.findtext("rec-number") or str(index)
        fields = []
        for field, paths in patterns.items():
            for path in paths:
                element = row.find(path)
                if element is not None:
                    raw = "".join(element.itertext()).strip()
                    fields.append((field, raw, element.get("name", raw) if field == "type" else raw, {"record": index, "path": path}))
                    break
        for field, path in (("author", "MedlineCitation/Article/AuthorList/Author"),
                            ("author", "contributors/authors/author"), ("editor", "contributors/secondary-authors/author")):
            for position, author in enumerate(row.findall(path), 1):
                raw = ET.tostring(author, encoding="unicode")
                literal = author.findtext("CollectiveName")
                if literal:
                    value = {"literal": literal}
                elif author.find("LastName") is not None:
                    value = {k: v for k, v in (("family", author.findtext("LastName")), ("given", author.findtext("ForeName")), ("suffix", author.findtext("Suffix"))) if v}
                else:
                    value = person("".join(author.itertext()))
                fields.append((field, raw, value, {"record": index, "path": path, "occurrence": position}))
        if row.tag == "PubmedArticle":
            fields.append(("type", row.tag, "article-journal", {"record": index, "element": row.tag}))
        yield key, fields


def normalized(field, value, fmt):
    if field == "type":
        return RIS_TYPES.get(value, TYPES.get(value, value))
    if field == "DOI":
        return doi(value) or value
    if field == "page":
        return re.sub(r"\s*[–—-]+\s*", "-", value) if isinstance(value, str) else value
    if field in {"volume", "issue", "number", "article-number", "edition", "ISBN"} and isinstance(value, int):
        return str(value)
    if field == "issued" and isinstance(value, str):
        match = re.match(r"^(\d{4})(?:[-/](\d{1,2})(?:[-/](\d{1,2}))?)?", value)
        return {"date-parts": [[int(part) for part in match.groups() if part]]} if match else {"literal": value}
    if fmt == "bibtex" and field == "title":
        return value.replace("{", "").replace("}", "")
    return value


def import_file(root, spec):
    path = inside(root, spec["file"])
    fmt = spec.get("format") or {".json": "json", ".bib": "bibtex", ".ris": "ris", ".enw": "endnote",
                                  ".ref": "refworks", ".xml": "xml", ".tag": "endnote"}.get(path.suffix.lower())
    fmt = {"csl": "json", "csl-json": "json", "crossref": "json", "bib": "bibtex",
           "pubmed": "xml", "cnki": "refworks", "endnote-tagged": "endnote"}.get(fmt, fmt)
    encoding = spec.get("encoding", "utf-8-sig")
    text = path.read_text(encoding=encoding)
    ns = spec["ns"]
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", ns):
        raise Problem(f"Invalid library namespace: {ns!r}")
    if fmt == "json":
        records = json_records(load(path))
    elif fmt == "bibtex":
        records = BibReader(text).records()
    elif fmt in {"ris", "endnote", "refworks"}:
        records = tagged_records(text, fmt)
    elif fmt == "xml":
        records = xml_records(text)
    else:
        raise Problem(f"Unknown bibliography format: {spec['file']}")
    result, fingerprint = {}, sha(path)
    for index, (key, fields) in enumerate(records, 1):
        record = f"{ns}/{key}"
        if record in result:
            raise Problem(f"Duplicate library key {record}")
        item, positions = {"id": record}, {}
        for field, raw, value, locator in fields:
            if field not in FIELDS or value in (None, "", []):
                continue
            if field in {"author", "editor"}:
                if isinstance(value, list):
                    values = value
                elif isinstance(value, dict):
                    values = [value]
                elif fmt == "bibtex":
                    values = [person(name, bib=True) for name in split_outer(value, r"\s+and\s+")]
                else:
                    values = [person(value)]
                item.setdefault(field, []).extend(values)
                value = values
            else:
                value = normalized(field, value, fmt)
                end_page = field == "page" and isinstance(locator, dict) and locator.get("tag") == "EP"
                if end_page:
                    item[field] = f"{item[field]}-{value}" if field in item else value
                elif field not in item or field == "issued" and isinstance(locator, dict) and locator.get("field") == "date":
                    item[field] = value
            rule = ("doi-prefix-and-case" if field == "DOI" and doi(raw) else
                    "ordered-name-parser" if field in {"author","editor"} and fmt != "json" else
                    "ris-page-end" if field == "page" and isinstance(locator,dict) and locator.get("tag") == "EP" else
                    "bibliographic-role-normalization" if raw != value else "identity")
            positions.setdefault(field, []).append({"locator": locator, "raw": raw, "value": value,
                                                    "normalized": value, "field_role": field, "rule": rule})
        if "type" not in item:
            item["type"] = "document"
        origin = {"file": spec["file"], "encoding": encoding, "format": fmt, "record": index,
                  "namespace": ns, "original_key": key, "sha256": fingerprint,
                  "source_id":source_id(spec["file"],fingerprint), "field_locations": positions}
        result[record] = {"item": item, "origin": origin}
    if not result:
        raise Problem(f"No bibliographic records in {spec['file']}")
    return result


def year(item):
    parts = item.get("issued", {}).get("date-parts", [[]])
    return str(parts[0][0]) if parts and parts[0] else ""


def names(item):
    return tuple(norm(" ".join(name.get(part, "") for part in ("literal", "given", "non-dropping-particle", "family", "suffix")))
                 for name in item.get("author", []))
