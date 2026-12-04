"""Format adapters for the section and evidence index."""
import json
from html.parser import HTMLParser
from pathlib import Path
import re
from xml.parsers import expat
from xml.etree import ElementTree as ET
from zipfile import ZipFile


def piece(text, **metadata):
    return dict(text=text.strip(), **metadata)


def lines(text, markdown=False, latex=False):
    pieces, buffer = [], []
    fenced = None

    def flush():
        if buffer:
            pieces.append(piece("\n".join(line for _, line in buffer),
                                lines=[buffer[0][0], buffer[-1][0]]))
            buffer.clear()

    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        fence = re.match(r"^ {0,3}(`{3,}|~{3,})", line) if markdown else None
        if fence:
            marker = fence[1]
            if fenced is None:
                fenced = marker
            elif marker.startswith(fenced):
                fenced = None
            buffer.append((number, line))
            continue
        heading = re.fullmatch(r"(#{1,6})[ \t]+(.+)", stripped) if markdown and not fenced else None
        command = re.match(r"\\(part|chapter|section|subsection|subsubsection|paragraph)\*?(?:\[[^\]]*\])?\{(.+)\}", stripped) if latex else None
        if heading or command:
            flush()
            level = len(heading[1]) if heading else ("part", "chapter", "section", "subsection", "subsubsection", "paragraph").index(command[1]) + 1
            title = re.sub(r"\s+#+$", "", heading[2]) if heading else command[2]
            pieces.append(piece(line, title=title, level=level, lines=[number, number]))
        elif stripped or fenced:
            buffer.append((number, line))
        else:
            flush()
    flush()
    for record in pieces:
        if latex:
            record["labels"] = re.findall(r"\\label\{([^}]+)\}", record["text"])
        if markdown and "|" in record["text"]:
            rows = record["text"].splitlines()
            if len(rows) >= 2 and all(re.fullmatch(r":?-{3,}:?", cell) for cell in split_row(rows[1])):
                record.update(kind="table", rows=[split_row(rows[0]), *map(split_row, rows[2:])])
    return pieces


def split_row(row):
    return [col.strip() for col in row.strip().strip("|").split("|")]


def safe_xml(data):
    # Accept public JATS doctypes while rejecting custom entity declarations.
    def refuse(*_):
        raise ValueError("custom XML entity declarations are unsupported")
    parser = expat.ParserCreate()
    parser.EntityDeclHandler = refuse
    parser.ExternalEntityRefHandler = refuse
    parser.Parse(data, True)
    return ET.fromstring(data)


def tag(node):
    return node.tag.rsplit("}", 1)[-1]


def body_text(node):
    return "".join(node.itertext()).strip()


def table_text(rows):
    return "\n".join("| " + " | ".join(row) + " |" for row in rows)


def jats(root):
    if tag(root) not in {"article", "article-set", "pmc-articleset", "book-part"}:
        raise ValueError("XML has no recognized scientific article root")
    result = []
    containers = {"article", "article-set", "pmc-articleset", "book-part", "front", "article-meta", "title-group", "body", "back"}

    def walk(node, level):
        kind = tag(node)
        anchor = {"native_id": node.get("id")} if node.get("id") else {}
        if kind in {"sec", "abstract", "app", "ref-list"}:
            title = next((body_text(c) for c in node if tag(c) == "title"), "")
            if title:
                result.append(piece(title, title=title, level=level, **anchor))
            for child in node:
                if tag(child) != "title":
                    walk(child, level + bool(title))
        elif kind in {"fig", "table-wrap"}:
            label = next((body_text(c) for c in node if tag(c) == "label"), "")
            description = [body_text(c) for c in node if tag(c) in {"caption", "table-wrap-foot"}]
            rows, complex_cells = [], False
            for row in (x for x in node.iter() if tag(x) == "tr"):
                cells = [c for c in row if tag(c) in {"td", "th"}]
                complex_cells |= any(c.get(k, "1") != "1" for c in cells for k in ("rowspan", "colspan"))
                rows.append([body_text(c) for c in cells])
            text = "\n".join([label, *description, table_text(rows)])
            result.append(piece(text, kind=kind, label=label, rows=rows,
                                cells_review=complex_cells, **anchor))
        elif kind in {"article-title", "p", "disp-formula", "boxed-text", "list", "ref", "fn"}:
            result.append(piece(body_text(node), kind=kind, **anchor))
            if kind == "p":
                for nested in node.iter():
                    if tag(nested) in {"disp-formula", "fig", "table-wrap"}:
                        walk(nested, level)
        elif kind in containers:
            for child in node:
                walk(child, level)
    walk(root, 1)
    return result


def docx(path):
    with ZipFile(path) as archive:
        root = safe_xml(archive.read("word/document.xml"))
        try:
            styles = safe_xml(archive.read("word/styles.xml"))
        except KeyError:
            styles = None
    word = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
    style_levels = {}
    if styles is not None:
        for style in styles:
            level = style.find(".//" + word + "outlineLvl")
            if level is not None:
                style_levels[style.get(word + "styleId")] = int(level.get(word + "val")) + 1
    records = []

    def paragraph(node):
        return "".join(n.text or "" if tag(n) == "t" else "\t" if tag(n) == "tab" else "\n"
                       for n in node.iter() if tag(n) in {"t", "tab", "br"})

    for position, node in enumerate(root.find(word + "body"), 1):
        if tag(node) == "p":
            style = node.find(".//" + word + "pStyle")
            outline = node.find(".//" + word + "outlineLvl")
            style_id = style.get(word + "val", "") if style is not None else ""
            match = re.fullmatch(r"heading\s*([1-9])", style_id, re.I)
            level = int(outline.get(word + "val")) + 1 if outline is not None else style_levels.get(style_id, int(match[1]) if match else None)
            text = paragraph(node)
            info = {"title": text, "level": level} if level and level <= 9 else {}
            for attr, value in node.attrib.items():
                if attr.endswith("}paraId"):
                    info["native_id"] = value
            records.append(piece(text, position=position, **info))
        elif tag(node) == "tbl":
            rows = [["\n".join(paragraph(p) for p in c.findall(word + "p"))
                     for c in r.findall(word + "tc")] for r in node.findall(word + "tr")]
            complex_cells = any(tag(n) in {"gridSpan", "vMerge", "hMerge"} for n in node.iter())
            caption = node.find("./" + word + "tblPr/" + word + "tblCaption")
            label = caption.get(word + "val") if caption is not None else None
            records.append(piece(table_text(rows), position=position, kind="table",
                                 rows=rows, cells_review=complex_cells,
                                 **({"label": label, "caption": label} if label else {})))
    return records


class ArticleHTML(HTMLParser):
    """Collect article/main content and retain source line locators."""
    ignored = {"head", "nav", "aside", "script", "style", "footer", "noscript"}
    blocks = {"p", "li", "blockquote", "pre", "figcaption", "caption", "div"}
    void = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self):
        super().__init__()
        self.stack, self.records = [], []
        self.buffer, self.rows, self.row = [], [], []
        self.anchor, self.start, self.level = None, 1, None
        self.table = None
        self.complex_cells = False

    def emit(self):
        text = " ".join("".join(self.buffer).split())
        if text:
            info = {"title": text, "level": self.level} if self.level else {}
            if self.anchor:
                info["native_id"] = self.anchor
            self.records.append((self.scope(), piece(text, lines=[self.start, self.getpos()[0]], **info)))
        self.buffer.clear()
        self.level, self.anchor = None, None
        self.start = self.getpos()[0]

    def scope(self):
        return 2 if "article" in self.stack else int("main" in self.stack)

    def handle_starttag(self, name, attrs):
        attrs = dict(attrs)
        if name in self.void:
            if name == "br" and not self.ignored.intersection(self.stack):
                self.buffer.append(" ")
            return
        hidden = bool(self.ignored.intersection(self.stack))
        if not hidden and not self.table and (name in self.blocks or name in {"article", "main", "table"} or re.fullmatch(r"h[1-6]", name)):
            self.emit()
            self.anchor = attrs.get("id")
            if re.fullmatch(r"h[1-6]", name):
                self.level = int(name[1])
        self.stack.append(name)
        if hidden:
            return
        if name == "table":
            self.table = (self.getpos()[0], attrs.get("id"))
            self.rows = []
            self.complex_cells = False
        if self.table and name in {"td", "th"}:
            self.complex_cells |= any(attrs.get(k, "1") != "1" for k in ("colspan", "rowspan"))

    def handle_endtag(self, name):
        if name not in self.stack:
            return
        if not self.ignored.intersection(self.stack):
            if self.table and name in {"td", "th"}:
                self.row.append(" ".join("".join(self.buffer).split()))
                self.buffer.clear()
            elif self.table and name == "tr":
                if self.row:
                    self.rows.append(self.row)
                self.row = []
                self.buffer.clear()
            elif self.table and name == "table":
                start, anchor = self.table
                self.records.append((self.scope(), piece(table_text(self.rows), kind="table",
                    native_id=anchor, rows=self.rows, cells_review=self.complex_cells,
                    lines=[start, self.getpos()[0]])))
                self.table = None
                self.buffer.clear()
            elif not self.table and (name in self.blocks or name in {"article", "main"} or re.fullmatch(r"h[1-6]", name)):
                self.emit()
        del self.stack[len(self.stack) - 1 - self.stack[::-1].index(name):]

    def handle_data(self, data):
        if not self.ignored.intersection(self.stack) and (not self.table or {"td", "th"}.intersection(self.stack)):
            if not self.buffer:
                self.start = self.getpos()[0]
            self.buffer.append(data)


def publisher(data):
    """Read explicit article section trees (including Elsevier's full text)."""
    keys = set(data) if isinstance(data, dict) else set()
    if "full-text-retrieval-response" in keys:
        response = data["full-text-retrieval-response"]
        data = response.get("originalText", {}).get("xocs:doc", {}).get("xocs:serial-item", {}).get("article", {})
        data = data.get("body", {})
    elif "article" in keys:
        data = data["article"]
    result = []

    def walk(node, level):
        title = node.get("title", node.get("section-title"))
        if isinstance(title, str) and title:
            result.append(piece(title, title=title, level=level, native_id=node.get("id")))
        paragraphs = node.get("paragraphs", node.get("para", []))
        for paragraph in paragraphs if isinstance(paragraphs, list) else [paragraphs]:
            text = paragraph.get("text", paragraph.get("$")) if isinstance(paragraph, dict) else paragraph
            if isinstance(text, str):
                anchor = paragraph.get("id") if isinstance(paragraph, dict) else None
                result.append(piece(text, native_id=anchor))
        sections = node.get("sections", node.get("section", []))
        if isinstance(sections, dict):
            sections = sections.get("section", sections)
        for child in sections if isinstance(sections, list) else [sections]:
            if isinstance(child, dict):
                walk(child, level + bool(title))
    if isinstance(data, dict) and {"sections", "section"}.intersection(data):
        walk(data, 1)
    if not result:
        raise ValueError("JSON lacks a recognized article section and paragraph structure")
    return result


def structured(path):
    ext = path.suffix.lower()
    if ext == ".docx":
        return docx(path), "docx"
    if ext in {".xml", ".jats", ".nxml"}:
        return jats(safe_xml(path.read_bytes())), "jats"
    if ext == ".json":
        return publisher(json.loads(path.read_text(encoding="utf-8-sig"))), "publisher-json"
    text = path.read_text(encoding="utf-8-sig")
    if "\x00" in text:
        raise ValueError("unexpected binary or UTF-16 input")
    if ext in {".html", ".htm"}:
        parser = ArticleHTML()
        parser.feed(text)
        parser.close()
        parser.emit()
        scope = max((level for level, _ in parser.records), default=0)
        return [record for level, record in parser.records if level == scope], "html"
    if ext in {".md", ".markdown", ".txt", ".tex"}:
        return lines(text, markdown=ext in {".md", ".markdown"}, latex=ext == ".tex"), "source-lines"
    raise ValueError("unsupported file type: " + ext)
