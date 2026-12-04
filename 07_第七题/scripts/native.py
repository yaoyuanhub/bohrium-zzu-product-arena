"""Read editable manuscript structures and preserve their native markup."""
from dataclasses import dataclass
from difflib import SequenceMatcher
import io
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from xml.sax.saxutils import quoteattr
from xml.etree import ElementTree as ET
from zipfile import ZipFile

from common import Problem
from documents import WORD
from formatting import output_key

W = WORD
ET.register_namespace("w", W[1:-1])
XMLSPACE = "{http://www.w3.org/XML/1998/namespace}space"
SUPPORTED = {".md", ".txt", ".tex", ".docx", ".xml", ".jats"}


@dataclass
class Block:
    text: str
    node: object = None
    targets: tuple = ()
    protected: bool = False
    part: str = ""


def serialize(root, original=None):
    result = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    if not original:
        return result
    opening = re.search(rb"<[A-Za-z_][^<>]*?>", result)
    if not opening:
        return result
    declared = set(re.findall(rb'xmlns:([\w.-]+)=', opening.group()))
    additions = []
    for _, (prefix, uri) in ET.iterparse(io.BytesIO(original), events=("start-ns",)):
        if prefix and prefix.encode() not in declared:
            additions.append(f" xmlns:{prefix}={quoteattr(uri)}".encode())
            declared.add(prefix.encode())
    insertion = opening.end() - (2 if opening.group().endswith(b"/>") else 1)
    return result[:insertion] + b"".join(additions) + result[insertion:]


def text_nodes(root):
    slots = []

    def walk(node):
        if node.text:
            slots.append((node, "text"))
        for child in node:
            walk(child)
            if child.tail:
                slots.append((child, "tail"))

    walk(root)
    if not slots:
        slots.append((root, "text"))
    return slots


class Manuscript:
    def __init__(self, file):
        self.file = file
        self.kind = file.suffix.lower()
        self.blocks, self.parts, self.entries = [], {}, {}
        self.bibliography_node = None
        self.doctype = b""
        self.note_calls = {}
        self.jats_original = None
        if self.kind == ".docx":
            self.read_docx()
        elif self.kind in {".xml", ".jats"}:
            self.read_jats()
        elif self.kind in SUPPORTED:
            self.blocks = [Block(file.read_text(encoding="utf-8-sig"))]
        else:
            raise Problem(f"Unsupported editable manuscript: {file.name}")
        self.text = "\n".join(block.text for block in self.blocks)
        self.protected = []
        cursor = 0
        for block in self.blocks:
            if block.protected:
                self.protected.append((cursor, cursor + len(block.text)))
            cursor += len(block.text) + 1
        offsets = []
        position = 0
        for block in self.blocks:
            offsets.append(position)
            position += len(block.text) + 1
        self.note_calls = {offsets[child]: offsets[parent] + call for child, (parent, call) in self.note_calls.items()}

    def read_docx(self):
        with ZipFile(self.file) as archive:
            for name in archive.namelist():
                if name in self.entries:
                    raise Problem("DOCX has duplicate package parts")
                self.entries[name] = archive.read(name)
        relevant = re.compile(r"word/(?:document|header\d+|footer\d+|footnotes|endnotes)\.xml$")
        for name, content in self.entries.items():
            if relevant.fullmatch(name):
                self.parts[name] = ET.fromstring(content)
        primary = self.parts["word/document.xml"]
        note_parts = {"footnoteReference": "footnotes", "endnoteReference": "endnotes"}
        notes = {}
        for element, part in note_parts.items():
            tree = self.parts.get(f"word/{part}.xml")
            if tree is not None:
                notes[element] = {node.get(W+"id"): node for node in tree if node.get(W+"type") is None}

        def add(p, part, note_call=None):
            runs = tuple(t for t in p.iter(W+"t"))
            text = "".join(t.text or "" for t in runs)
            tags = {element.tag.rsplit("}", 1)[-1] for element in p.iter()}
            complex_tags = {"instrText", "fldChar", "fldSimple", "drawing", "ins", "del", "hyperlink", "object", "sdt"}
            protected = bool(tags & complex_tags)
            own = len(self.blocks)
            if text or protected or tags & note_parts.keys():
                self.blocks.append(Block(text, p, runs, protected, part))
                if note_call:
                    self.note_calls[own] = note_call
            offset = 0
            for ref in p.iter():
                local = ref.tag.rsplit("}", 1)[-1]
                if ref.tag == W+"t":
                    offset += len(ref.text or "")
                if local in notes:
                    note = notes[local].pop(ref.get(W+"id"), None)
                    if note is not None:
                        for paragraph in note.iter(W+"p"):
                            add(paragraph, f"word/{note_parts[local]}.xml", (own, offset))
        for p in primary.iter(W+"p"):
            add(p, "word/document.xml")
        for part, tree in self.parts.items():
            if re.search(r"/(?:header|footer)\d", part):
                for p in tree.iter(W+"p"):
                    add(p, part)
        for element, records in notes.items():
            for note in records.values():
                for p in note.iter(W+"p"):
                    add(p, f"word/{note_parts[element]}.xml")

    def read_jats(self):
        raw = self.file.read_bytes()
        self.jats_original = raw
        doctype = re.search(rb"<!DOCTYPE[^>[]*(?:\[[\s\S]*?\]\s*)?>", raw)
        if doctype:
            self.doctype = doctype.group()
        tree = ET.fromstring(raw)
        local = lambda node: node.tag.rsplit("}", 1)[-1]
        if local(tree) != "article":
            raise Problem("Expected a JATS article document")
        self.parts["jats"] = tree
        self.bibliography_node = next((e for e in tree.iter() if local(e) == "ref-list"), None)
        refs = set()
        if self.bibliography_node is not None:
            for ref in self.bibliography_node:
                if local(ref) == "ref":
                    rid = ref.get("id")
                    if not rid or rid in refs:
                        raise Problem("JATS reference ids are missing or duplicated")
                    refs.add(rid)
        nested = set()
        for p in tree.iter():
            if local(p) not in {"p", "caption", "td", "th"} or p in nested:
                continue
            if self.bibliography_node is not None and any(p is e for e in self.bibliography_node.iter()):
                continue
            nested.update(list(p.iter())[1:])
            values = []
            for node in p.iter():
                if local(node) == "xref" and node.get("ref-type") == "bibr":
                    targets = set(node.get("rid", "").split())
                    if not targets or not targets <= refs:
                        raise Problem("JATS input has unresolved bibr xref")
                    values.append(node)
            if p.text or values or list(p):
                self.blocks.append(Block("".join(p.itertext()), p, tuple(values),
                                         bool(set(local(c) for c in p.iter()) & {"inline-formula", "disp-formula", "table-wrap", "code"}),
                                         "jats"))
        if self.bibliography_node is not None:
            self.blocks.append(Block("References", part="jats-bibliography"))
            for ref in self.bibliography_node:
                if local(ref) != "ref":
                    continue
                label = next((n.text for n in ref if local(n) == "label"), None)
                body = " ".join("".join(n.itertext()) for n in ref if local(n) != "label")
                if label and label.strip("[]").isdigit():
                    self.blocks.append(Block(f"[{label.strip('[]')}] {body}", part="jats-bibliography"))

    def write(self, target, revised, bibliography, citations, style, library_items=None, rebuild_jats=True):
        if self.kind == ".docx":
            self.write_docx(target, revised)
        elif self.kind in {".xml", ".jats"}:
            self.write_jats(target, revised, bibliography, citations, style, library_items or {}, rebuild_jats)
        elif self.kind == ".tex":
            self.write_tex(target, revised, bibliography, citations, library_items or {})
        else:
            target.write_text(revised, encoding="utf-8")

    def changed_blocks(self, revised):
        original = self.text.split("\n")
        new = revised.split("\n")
        changes = {}
        for action, i, j, a, b in SequenceMatcher(None, original, new, autojunk=False).get_opcodes():
            if action == "equal":
                continue
            common = min(j-i, b-a)
            for offset in range(common):
                changes[i+offset] = new[a+offset]
            for index in range(i+common, j):
                changes[index] = ""
            if a+common < b:
                key = i+common-1
                changes[key] = changes.get(key, original[key] if key >= 0 else "") + "\n" + "\n".join(new[a+common:b])
        return changes

    def write_docx(self, target, revised):
        if any("\n" in block.text for block in self.blocks):
            raise Problem("DOCX requires one flattened text unit per paragraph")
        changes = self.changed_blocks(revised)
        parents = {child: parent for root in self.parts.values() for parent in root.iter() for child in parent}
        for index, new in changes.items():
            if index < 0 or index >= len(self.blocks):
                raise Problem("Could not align DOCX paragraphs")
            block = self.blocks[index]
            if block.protected:
                raise Problem(f"Complex DOCX paragraph is protected: {block.part}, paragraph {index+1}")
            lines = new.split("\n")
            update_runs(block, lines[0], parents)
            position = list(parents[block.node]).index(block.node)
            for offset, line in enumerate(lines[1:], 1):
                p = ET.Element(W+"p")
                append_word(p, line)
                parents[block.node].insert(position+offset, p)
        for name, tree in self.parts.items():
            self.entries[name] = serialize(tree, self.entries[name])
        with ZipFile(target, "w", compression=8) as archive:
            for name, content in self.entries.items():
                archive.writestr(name, content)

    def write_jats(self, target, revised, bibliography, citations, style, library_items, rebuild):
        root = self.parts["jats"]
        ns = root.tag.split("}")[0] + "}" if "}" in root.tag else ""
        changes = self.changed_blocks(revised)
        if -1 in changes:
            raise Problem("Cannot add a standalone paragraph before the JATS article body")
        for index, block in enumerate(self.blocks):
            if block.part != "jats":
                continue
            new = changes.get(index, block.text)
            if block.protected and new != block.text:
                raise Problem(f"Protected JATS paragraph {index+1}")
            if "\n" in new:
                new = new.split("\n", 1)[0]
            selected = [row for row in citations if row.get("block") == index and not row.get("held")]
            if not selected and new == block.text:
                continue
            update_jats(block, new, selected, ns, rebuild)
        if not rebuild:
            encoded = serialize(root, self.jats_original)
            target.write_bytes(encoded.replace(b"?>", b"?>\n"+self.doctype, 1) if self.doctype else encoded)
            return
        refs = self.bibliography_node
        if refs is None:
            back = root.find(ns+"back")
            if back is None:
                back = ET.SubElement(root, ns+"back")
            refs = ET.SubElement(back, ns+"ref-list")
        for child in list(refs):
            if child.tag == ns+"ref":
                refs.remove(child)
        for index, (key, entry) in enumerate(bibliography, 1):
            citation = ET.SubElement(refs, ns+"ref", {"id": output_key(key)})
            ET.SubElement(citation, ns+"label").text = str(index)
            item = library_items.get(key, {})
            formatted = ET.SubElement(citation, ns+"element-citation", {"publication-type": "journal" if item.get("type") == "article-journal" else "book" if item.get("type") in {"book", "chapter"} else "other"})
            for role in ("author", "editor"):
                if not item.get(role):
                    continue
                group = ET.SubElement(formatted, ns+"person-group", {"person-group-type": role})
                for person in item[role]:
                    if person.get("literal"):
                        ET.SubElement(group, ns+"collab").text = person["literal"]
                    else:
                        name = ET.SubElement(group, ns+"name")
                        for field, tag in (("family", "surname"), ("given", "given-names"), ("suffix", "suffix")):
                            if person.get(field):
                                ET.SubElement(name, ns+tag).text = person[field]
            for field, tag in (("title", "article-title"), ("container-title", "source"), ("volume", "volume"), ("issue", "issue"),
                               ("article-number", "elocation-id"), ("publisher", "publisher-name")):
                if item.get(field):
                    ET.SubElement(formatted, ns+tag).text = str(item[field])
            date = item.get("issued", {}).get("date-parts", [[]])
            if date and date[0]:
                ET.SubElement(formatted, ns+"year").text = str(date[0][0])
            if item.get("page"):
                pages = str(item["page"]).split("-", 1)
                ET.SubElement(formatted, ns+"fpage").text = pages[0]
                if len(pages) == 2:
                    ET.SubElement(formatted, ns+"lpage").text = pages[1]
            if item.get("DOI"):
                ET.SubElement(formatted, ns+"pub-id", {"pub-id-type": "doi"}).text = item["DOI"]
        encoded = serialize(root, self.jats_original)
        if self.doctype:
            encoded = encoded.replace(b"?>", b"?>\n"+self.doctype, 1)
        target.write_bytes(encoded)

    def write_tex(self, target, revised, bibliography, citations, library_items):
        if not citations or not bibliography:
            target.write_text(revised, encoding="utf-8")
            return
        if re.search(r"\\(?:addbibresource|printbibliography)\b", revised):
            revised, count = re.subn(r"\\addbibresource\s*(?:\[[^\]]*\])?\{[^{}]+\}", r"\\addbibresource{references.bib}", revised)
            if count != 1:
                raise Problem("Expected one biblatex resource declaration")
        else:
            refs = [r"\begin{thebibliography}{99}"]
            for key, entry in bibliography:
                entry = re.sub(r"^\[\d+\]\s*", "", entry)
                refs.append(r"\bibitem{" + output_key(key) + "} " + tex_escape(entry))
            refs.append(r"\end{thebibliography}")
            replacement = "\n".join(refs)
            match = re.search(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}", revised, re.S)
            if not match:
                match = re.search(r"\\bibliography\{[^{}]+\}", revised)
            if match:
                revised = revised[:match.start()] + replacement + revised[match.end():]
            elif r"\end{document}" in revised:
                revised = revised.replace(r"\end{document}", replacement + "\n" + r"\end{document}", 1)
            else:
                raise Problem("LaTeX document has no safe bibliography insertion anchor")
        target.write_text(revised, encoding="utf-8")


def tex_escape(text):
    pairs = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#",
             "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}
    return "".join(pairs.get(char, char) for char in text)


def update_jats(block, new, selected, ns, rebuild):
    p = block.node
    if rebuild:
        for parent in list(p.iter()):
            for index, child in reversed(list(enumerate(parent))):
                if child.tag.rsplit("}", 1)[-1] != "xref" or child.get("ref-type") != "bibr":
                    continue
                replacement = "".join(child.itertext()) + (child.tail or "")
                if index:
                    previous = parent[index-1]
                    previous.tail = (previous.tail or "") + replacement
                else:
                    parent.text = (parent.text or "") + replacement
                parent.remove(child)
    marker_positions = []
    cursor = 0
    for i, row in enumerate(selected):
        start = new.find(row["marker"], cursor)
        if start < 0:
            raise Problem("Could not align JATS citation marker")
        cursor = start + len(row["marker"])
        marker_positions.append((start, cursor, chr(0xF0000+i), row))
    for start, end, token, _ in reversed(marker_positions):
        new = new[:start] + token + new[end:]
    slots = text_nodes(p)
    original = [getattr(node, attr) or "" for node, attr in slots]
    locations = [index for index, value in enumerate(original) for _ in value]
    parts = [""] * len(slots)
    for code, i, j, a, b in SequenceMatcher(None, "".join(original), new, autojunk=False).get_opcodes():
        if code == "equal":
            for index, char in enumerate(new[a:b], i):
                parts[locations[index]] += char
        elif code in {"insert", "replace"}:
            position = locations[i] if i < len(locations) else len(parts)-1
            parts[position] += new[a:b]
    parent_of = {child: parent for parent in p.iter() for child in parent}
    by_token = {token: row for _, _, token, row in marker_positions}
    for (node, attr), value in zip(slots, parts):
        segments = re.split(r"([\U000f0000-\U000ffffd])", value)
        setattr(node, attr, segments[0])
        if len(segments) == 1:
            continue
        parent = node if attr == "text" else parent_of[node]
        index = 0 if attr == "text" else list(parent).index(node)+1
        for offset, i in enumerate(range(1, len(segments), 2)):
            row = by_token[segments[i]]
            ref = ET.Element(ns+"xref", {"ref-type": "bibr", "rid": " ".join(output_key(k) for k in row["keys"])})
            ref.text, ref.tail = row["marker"], segments[i+1]
            parent.insert(index+offset, ref)


def set_word(node, value):
    node.text = value
    if value != value.strip():
        node.set(XMLSPACE, "preserve")


def append_word(p, line):
    for token in re.split(r"(<sup>.*?</sup>|\*[^*\n]+\*)", line):
        if not token:
            continue
        run = ET.SubElement(p, W+"r")
        if token.startswith("<sup>"):
            ET.SubElement(ET.SubElement(run, W+"rPr"), W+"vertAlign", {W+"val": "superscript"})
            token = token[5:-6]
        elif token.startswith("*") and token.endswith("*") and len(token) > 2:
            ET.SubElement(ET.SubElement(run, W+"rPr"), W+"i")
            token = token[1:-1]
        set_word(ET.SubElement(run, W+"t"), token)


def update_runs(block, new, parents):
    if not block.targets:
        append_word(block.node, new)
        return
    ends = []
    for i, node in enumerate(block.targets):
        ends.extend([i] * len(node.text or ""))
    revised = [""] * len(block.targets)
    for code, i, j, a, b in SequenceMatcher(None, block.text, new, autojunk=False).get_opcodes():
        if code == "equal":
            for position in range(i, j):
                revised[ends[position]] += block.text[position]
        elif code in {"insert", "replace"}:
            index = ends[i] if i < len(ends) else len(revised)-1
            # A superscript marker is kept whole even when SequenceMatcher splits its brackets.
            revised[index] += new[a:b]
    if "<sup>" in new:
        marker = re.compile(r"<sup>.*?</sup>")
        for match in marker.finditer(new):
            owners = []
            offset = 0
            for i, part in enumerate(revised):
                if offset < match.end() and offset+len(part) > match.start():
                    owners.append(i)
                offset += len(part)
            if len(owners) > 1:
                start_owner = owners[0]
                last_owner = owners[-1]
                position = sum(len(part) for part in revised[:start_owner])
                last_start = sum(len(part) for part in revised[:last_owner])
                tail = revised[last_owner][match.end()-last_start:]
                revised[start_owner] = revised[start_owner][:match.start()-position] + match.group()
                for i in owners[1:]:
                    revised[i] = ""
                revised[last_owner] = tail
    for node, value in zip(block.targets, revised):
        if "<sup>" not in value:
            set_word(node, value)
            continue
        run = parents[node]
        paragraph = parents[run]
        position = list(paragraph).index(run)
        first, *rest = re.split(r"(<sup>.*?</sup>)", value)
        set_word(node, first)
        for offset, piece in enumerate(filter(None, rest), 1):
            temp = ET.Element(W+"p")
            append_word(temp, piece)
            paragraph.insert(position+offset, temp[0])


def preview(target, root=None):
    if target.suffix == ".docx":
        converter = shutil.which("soffice") or shutil.which("libreoffice")
        if not converter:
            if os.name != "nt":
                return None, "DOCX preview unavailable: LibreOffice not found"
            export_script = (
                "import sys,win32com.client\n"
                "word=win32com.client.DispatchEx('Word.Application')\n"
                "word.Visible=False\nword.DisplayAlerts=0\nword.AutomationSecurity=3\n"
                "try:\n doc=word.Documents.Open(sys.argv[1],ReadOnly=True,AddToRecentFiles=False)\n"
                " try: doc.ExportAsFixedFormat(sys.argv[2],17)\n finally: doc.Close(False)\n"
                "finally: word.Quit()\n")
            command = [sys.executable, "-B", "-c", export_script, str(target), str(target.with_suffix(".pdf"))]
        else:
            profile = (target.parent / ".office-profile").resolve().as_uri()
            command = [converter, f"-env:UserInstallation={profile}", "--headless", "--convert-to",
                       "pdf", "--outdir", str(target.parent), str(target)]
        calls = [command]
    elif target.suffix == ".tex":
        converter = shutil.which("pdflatex")
        if not converter:
            return None, "TeX preview unavailable: pdflatex not found"
        command = [converter, "-no-shell-escape", "-interaction=nonstopmode", "-halt-on-error", target.name]
        if r"\addbibresource" in target.read_text(encoding="utf-8"):
            biber = shutil.which("biber")
            if not biber:
                return None, "TeX preview unavailable: biber not found"
            calls = [command, [biber, target.stem], command, command]
        else:
            calls = [command, command]
    else:
        return None, None
    try:
        last = None
        environment = None
        if target.suffix == ".tex":
            environment = dict(os.environ, openin_any="p", openout_any="p")
        for call in calls:
            last = subprocess.run(call, cwd=target.parent, capture_output=True, timeout=40, env=environment)
            if last.returncode:
                detail = last.stderr.decode(errors="replace").strip() or last.stdout.decode(errors="replace").strip()
                return None, f"Preview failed for {target.name}: {detail[-500:]}"
        output = target.with_suffix(".pdf")
        if not output.exists() or not output.read_bytes().startswith(b"%PDF-"):
            return None, "Renderer did not produce a PDF"
        if target.suffix == ".tex":
            log = target.with_suffix(".log").read_text(encoding="utf-8", errors="replace")
            if re.search(r"undefined (?:references|citations)|Citation .* undefined|Reference .* undefined", log, re.I):
                output.unlink()
                return None, "TeX preview log shows unresolved references"
        if shutil.which("pdftotext"):
            doc = subprocess.run(["pdftotext", str(output), "-"], capture_output=True, timeout=18)
            if re.search(r"Error!\s*Reference source not found|未找到引用源", doc.stdout.decode("utf-8", "replace"), re.I):
                output.unlink()
                return None, "Rendered PDF has broken references"
        return output, None
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, f"Preview unavailable: {exc}"
