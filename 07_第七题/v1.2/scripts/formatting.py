"""Display and portable bibliography serialization."""
import re
import shutil
import subprocess
import tempfile
from html.parser import HTMLParser
from pathlib import Path

from common import Problem, dump, inside, norm
from library import import_file, year

STYLE_NAMES = {"numeric", "gb2015", "superscript", "apa7", "footnote", "pandoc", "latex"}
TAGS = {"article-journal": "J", "book": "M", "chapter": "M", "paper-conference": "C", "report": "R", "thesis": "D"}
RIS_TYPES = {"article-journal": "JOUR", "book": "BOOK", "chapter": "CHAP", "paper-conference": "CPAPER",
             "report": "RPRT", "thesis": "THES", "manuscript": "UNPB", "document": "GEN"}
BIB_TYPES = {"article-journal": "article", "book": "book", "chapter": "incollection", "paper-conference": "inproceedings",
             "report": "techreport", "thesis": "thesis", "manuscript": "unpublished", "document": "misc"}
BIB_FIELDS = {"title": "title", "author": "author", "editor": "editor", "container-title": "journal", "volume": "volume",
              "issue": "number", "page": "pages", "article-number": "eid", "DOI": "doi", "URL": "url", "ISBN": "isbn",
              "publisher": "publisher", "publisher-place": "address", "edition": "edition", "language": "language"}
RIS_FIELDS = {"title": "TI", "author": "AU", "editor": "ED", "container-title": "JO", "volume": "VL", "issue": "IS",
              "page": "SP", "article-number": "C7", "DOI": "DO", "URL": "UR", "ISBN": "SN",
              "publisher": "PB", "publisher-place": "CY", "language": "LA"}


def family(name):
    return name.get("literal") or " ".join(filter(None, (name.get("non-dropping-particle"), name.get("family"))))


def author_line(people, apa=False):
    result = []
    for name in people:
        initials = " ".join(part[0] + "." for part in re.findall(r"[^\W\d_]+", name.get("given", "")))
        if apa:
            result.append(", ".join(filter(None, (family(name), initials, name.get("suffix")))))
        else:
            result.append(" ".join(filter(None, (family(name), initials, name.get("suffix")))))
    if apa and len(result) > 20:
        return ", ".join(result[:19]) + ", … " + result[-1]
    if apa and len(result) > 1:
        return ", ".join(result[:-1]) + ", & " + result[-1]
    if not apa and len(result) > 3:
        return ", ".join(result[:3]) + (", 等" if re.search(r"[\u4e00-\u9fff]", result[0]) else ", et al.")
    return ", ".join(result)


def alpha(index):
    if index < 26:
        return chr(ord("a") + index)
    return alpha(index // 26 - 1) + alpha(index % 26)


class BibliographyHTML(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=False)
        self.entries = []
        self.depth = 0
        self.current = []
        self.key = ""

    def handle_starttag(self, tag, attrs):
        if self.depth:
            self.current.append(self.get_starttag_text())
            self.depth += tag == "div"
        elif tag == "div":
            attrs = dict(attrs)
            key = attrs.get("id", "")
            if key.startswith("ref-") and "csl-entry" in attrs.get("class", "").split():
                self.key, self.depth = key[4:], 1

    def handle_endtag(self, tag):
        if self.depth:
            self.depth -= tag == "div"
            if self.depth:
                self.current.append(f"</{tag}>")
            else:
                self.entries.append((self.key, "".join(self.current).strip()))
                self.current = []

    def handle_data(self, data):
        if self.depth:
            self.current.append(data)

    def handle_entityref(self, name):
        self.handle_data(f"&{name};")

    def handle_charref(self, name):
        self.handle_data(f"&#{name};")


class WordCitationHTML(HTMLParser):
    """Translate citeproc's inline formatting to the Word writer's input."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.tags = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        opening, closing = "", ""
        if tag in {"i", "em"} or tag == "span" and "font-style:italic" in attrs.get("style", "").replace(" ", ""):
            opening = closing = "*"
        elif tag in {"b", "strong"}:
            opening = closing = "**"
        elif tag in {"sup", "sub"}:
            opening, closing = f"<{tag}>", f"</{tag}>"
        elif tag == "a":
            href = attrs.get("href", "")
            if not re.fullmatch(r"https?://[^\s()<>\[\]]+", href):
                raise Problem("Unsupported CSL hyperlink target for Word")
            opening, closing = "[", f"]({href})"
        elif tag == "br":
            self.parts.append(" ")
            return
        elif tag not in {"span", "div", "p"}:
            raise Problem(f"Unsupported CSL inline element for Word: {tag}")
        self.parts.append(opening)
        self.tags.append((tag, closing))

    def handle_endtag(self, tag):
        if not self.tags or self.tags[-1][0] != tag:
            raise Problem("Unbalanced CSL inline formatting for Word")
        self.parts.append(self.tags.pop()[1])

    def handle_data(self, text):
        self.parts.append(re.sub(r"\s*\n\s*", " ", text))


def word_csl(fragment):
    parser = WordCitationHTML()
    parser.feed(fragment)
    parser.close()
    if parser.tags:
        raise Problem("Unbalanced CSL fragment for Word")
    return "".join(parser.parts).strip()


class Style:
    def __init__(self, root, style, order, items):
        self.name = style if isinstance(style, str) else "csl"
        self.order = list(order)
        self.items = items
        self.suffix = {}
        self.labels = {}
        self.display = {}
        self.keys = {key: output_key(key) for key in order}
        if not isinstance(style, str):
            self.csl = inside(root, style["csl"])
        elif self.name not in STYLE_NAMES:
            self.csl = inside(root, style)
            self.name = "csl"
        if self.name != "apa7":
            return
        groups = {}
        self.order.sort(key=lambda key: (self.authors(key), year(items[key]), norm(items[key].get("title", ""))))
        for key in self.order:
            full = self.authors(key)
            label = full[0] if full else self.items[key].get("title", "")
            if len(full) == 2:
                label = " & ".join(full)
            elif len(full) > 2:
                label += " et al."
            self.labels[key] = label
            groups.setdefault((label, year(self.items[key])), []).append(key)
        for keys in groups.values():
            authors = {self.authors(key) for key in keys}
            if len(authors) > 1:
                for key in keys:
                    names = self.authors(key)
                    if len(names) > 2:
                        n = next((i for i in range(2, len(names)+1) if not any(
                            other != names and names[:i] == other[:i] for other in authors)), len(names))
                        self.labels[key] = ", ".join(names[:n]) + (" et al." if n < len(names) else "")
            for same in authors:
                group = [key for key in keys if self.authors(key) == same]
                if len(group) > 1:
                    self.suffix.update({key: alpha(i) for i, key in enumerate(group)})
        for key in self.order:
            people = items[key].get("author") or items[key].get("editor") or []
            if not people:
                continue
            collisions = [items[k].get("author", [{}])[0] for k in self.order if k != key and items[k].get("author") and
                          family(items[k]["author"][0]) == family(people[0]) and items[k]["author"][0].get("given") != people[0].get("given")]
            if collisions and people[0].get("given"):
                initials = " ".join(word[0] + "." for word in people[0]["given"].split())
                self.labels[key] = initials + " " + self.labels[key]

    def authors(self, key):
        item = self.items[key]
        return tuple(family(person) for person in item.get("author") or item.get("editor") or [])

    def date(self, key):
        return (year(self.items[key]) or "n.d.") + self.suffix.get(key, "")

    def marker(self, keys, numbers, index, locator=None):
        keys = list(dict.fromkeys(keys))
        if self.name == "apa7":
            labels = [self.labels[k] + ", " + self.date(k) for k in sorted(keys, key=self.order.index)]
            return "(" + "; ".join(labels) + (", p. " + str(locator) if locator else "") + ")"
        if self.name == "pandoc":
            return "[" + "; ".join("@" + self.keys[k] + (", p. " + str(locator) if locator else "") for k in keys) + "]"
        if self.name == "latex":
            return "\\cite" + (f"[{locator}]" if locator else "") + "{" + ",".join(self.keys[k] for k in keys) + "}"
        if self.name == "footnote":
            return f"[^citesync-{index}]"
        if self.name == "csl":
            return self.display[index]
        values = sorted({numbers[key] for key in keys})
        ranges = []
        while values:
            first = last = values.pop(0)
            while values and values[0] == last + 1:
                last = values.pop(0)
            ranges.extend([str(first), str(last)] if last == first + 1 else
                          [f"{first}–{last}"] if last > first else [str(first)])
        display = ",".join(ranges) + (":" + str(locator) if locator else "")
        return f"<sup>[{display}]</sup>" if self.name == "superscript" else f"[{display}]"

    def entry(self, key):
        item = self.items[key]
        title = item.get("title", "")
        people = author_line(item.get("author") or item.get("editor") or [], self.name == "apa7")
        if people and not item.get("author") and item.get("editor"):
            people += " (Ed.)." if len(item["editor"]) == 1 else " (Eds.)."
        journal = item.get("container-title", "")
        volume = item.get("volume", "")
        issue = item.get("issue", "")
        page = item.get("page", "")
        article = item.get("article-number", "")
        identifier = item.get("DOI", "")
        url = "https://doi.org/" + identifier if identifier else item.get("URL", "")
        kind = item.get("type")
        if self.name == "apa7":
            periodical = f"*{journal}*" if journal else ""
            if volume:
                periodical += f", *{volume}*"
            if issue:
                periodical += f"({issue})"
            if article or page:
                periodical += ", " + (f"Article {article}" if article else page)
            if not journal:
                periodical = item.get("publisher", "")
            if kind == "chapter" and journal:
                editor = author_line(item.get("editor", []), True)
                periodical = "In " + (editor + " (Ed.), " if editor else "") + f"*{journal}*" + (f" (pp. {page})" if page else "")
                if item.get("publisher"):
                    periodical += ". " + item["publisher"]
            return " ".join(v for v in [people.rstrip(".") + "." if people else "", "(" + self.date(key) + ").",
                                         (f"*{title}*" if kind in {"book", "report", "thesis"} else title).rstrip(".") + ".",
                                         periodical.rstrip(".") + "." if periodical else "", url] if v)
        location = str(volume)
        if issue:
            location += f"({issue})"
        locator = article or page
        publication = ", ".join(v for v in [journal, year(item), location] if v)
        if kind != "article-journal":
            publisher = ": ".join(filter(None, [item.get("publisher-place", ""), item.get("publisher", "")]))
            publication = ", ".join(v for v in [publisher, year(item)] if v) or publication
        if locator:
            publication += (": " if publication else "") + locator
        tag = f"[{TAGS[kind]}]" if self.name == "gb2015" and kind in TAGS else ""
        people = people.rstrip(".") + "." if people else ""
        if self.name == "gb2015" and kind in {"chapter", "paper-conference"} and journal:
            editors = author_line(item.get("editor", []))
            publication = " // " + ". ".join(filter(None, [editors, journal, publication]))
            return " ".join(filter(None, [people, title + tag + publication + ".", "DOI: " + identifier if identifier else ""]))
        return " ".join(filter(None, [people, (title + tag).rstrip(".") + ".",
                                      publication.rstrip(".") + "." if publication else "", "DOI: " + identifier if identifier else url]))

    def entries(self, numbers):
        if self.name == "csl":
            return self.bibliography
        return [self.entry(key) if self.name == "apa7" else f"[{numbers[key]}] {self.entry(key)}" for key in self.order]

    def render_csl(self, groups):
        if not shutil.which("pandoc"):
            raise Problem("Specified CSL requires Pandoc with citeproc")
        with tempfile.TemporaryDirectory() as tmp:
            bibliography = Path(tmp) / "library.json"
            dump(bibliography, [dict(self.items[key], id=self.keys[key]) for key in self.order])
            text = "\n\n".join(f"CITESYNC{i} [" + "; ".join("@" + self.keys[k] + (
                ", p. " + str(locator) if locator else "") for k in keys) + "]" for i, keys, locator in groups)
            if not groups:
                text = "---\nnocite: '@*'\n---\n"
            call = subprocess.run(["pandoc", "-f", "markdown", "-t", "html", "--citeproc", "--bibliography", str(bibliography),
                                   "--csl", str(self.csl)], input=text, capture_output=True, text=True, encoding="utf-8", timeout=45)
            if call.returncode or re.search(r"not found|undefined", call.stderr, re.I):
                raise Problem("Pandoc citeproc failed: " + call.stderr[:400])
            self.display = {int(i): value.strip() for i, value in re.findall(r"<p>CITESYNC(\d+)\s+(.*?)</p>", call.stdout, re.S)}
            reader = BibliographyHTML()
            reader.feed(call.stdout)
            entries = reader.entries
            if set(self.display) != {i for i, _, _ in groups} or len(entries) != len(self.order) or {k for k, _ in entries} != set(self.keys.values()):
                raise Problem("Pandoc returned a missing or unsupported citation or bibliography entry")
            key_index = {rendered: canonical for canonical, rendered in self.keys.items()}
            self.order = [key_index[key] for key, _ in entries]
            self.bibliography = [re.sub(r"\s*\n\s*", " ", value).strip() for _, value in entries]


def output_key(key):
    return "cs-" + key.encode("utf-8").hex()


def serialize_names(people, bib):
    result = []
    for person in people:
        if "literal" in person:
            result.append("{" + person["literal"] + "}")
        else:
            result.append(", ".join(filter(None, (family(person), person.get("suffix"), person.get("given")))))
    return " and ".join(result) if bib else result


def catalog(out, records):
    bib_output, ris_output = [], []
    for item in records:
        kind = item.get("type", "document")
        bib = [f"@{BIB_TYPES.get(kind, 'misc')}{{{output_key(item['id'])},"]
        ris = [f"TY  - {RIS_TYPES.get(kind, 'GEN')}", f"ID  - {output_key(item['id'])}"]
        for field, name in BIB_FIELDS.items():
            value = item.get(field)
            if not value:
                continue
            if field in {"author", "editor"}:
                serialized = serialize_names(value, True)
            else:
                serialized = str(value)
            name = "booktitle" if field == "container-title" and kind in {"chapter", "paper-conference"} else name
            bib.append(f"  {name} = {{{serialized}}},")
        for field, name in RIS_FIELDS.items():
            value = item.get(field)
            if value:
                for piece in serialize_names(value, False) if field in {"author", "editor"} else [value]:
                    ris.append(f"{name}  - {piece}")
        if year(item):
            bib.append(f"  year = {{{year(item)}}},")
            ris.append(f"PY  - {year(item)}")
        bib_output.append("\n".join([*bib, "}"]))
        ris_output.append("\n".join([*ris, "ER  - "]))
    (out / "references.bib").write_text("\n\n".join(bib_output) + "\n", encoding="utf-8")
    (out / "references.ris").write_text("\n\n".join(ris_output) + "\n", encoding="utf-8")
    return verify_catalog(out, records)


def verify_catalog(out, records):
    issues = []
    if not records:
        return issues
    for filename in ("references.bib", "references.ris"):
        library = import_file(out, {"file": filename, "ns": "export"})
        for item in records:
            current = library.get("export/" + output_key(item["id"]), {}).get("item", {})
            fields = {"title", "author", "editor", "type", "container-title", "volume", "issue", "page", "article-number", "DOI"}
            for field in sorted(fields):
                expected, observed = item.get(field), current.get(field)
                if filename.endswith(".ris") and field in {"author", "editor"} and expected:
                    expected = [part if "literal" in part else ({**part, "family": family(part)} if "non-dropping-particle" in part else part)
                                for part in expected]
                    expected = [{k: v for k, v in part.items() if k != "non-dropping-particle"} for part in expected]
                if observed != expected:
                    issues.append({"status": "export-field-review", "file": filename, "record": item["id"], "field": field,
                                   "expected": expected, "observed": observed})
            if not current or year(item) != year(current):
                issues.append({"status": "export-year-review", "file": filename, "record": item["id"]})
    return issues
