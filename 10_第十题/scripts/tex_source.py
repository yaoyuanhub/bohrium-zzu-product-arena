"""Read literal TeX declarations with stable source locations."""
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import tempfile
import unicodedata


class Review(ValueError):
    """An ambiguity that calls for reading the original material."""


def read(path):
    return path.read_text(encoding="utf-8-sig")


def load(path):
    def invalid(token):
        raise ValueError(f"Non-JSON constant: {token}")
    return json.loads(read(Path(path)), parse_constant=invalid)


def dump(data, path=None):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if path is None:
        print(text, end="")
    else:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")


def atomic_copy(data, path):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as staged:
        temp = Path(staged.name)
        try:
            staged.write(data)
            staged.flush()
            os.fsync(staged.fileno())
        except BaseException:
            staged.close()
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def sha(path):
    with Path(path).open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def ws(text):
    return " ".join(text.split())


def normalized(text):
    return ws(unicodedata.normalize("NFKC", text)).casefold()


def within(root, rel):
    root = Path(root).resolve()
    if not isinstance(rel, str) or not rel or Path(rel).is_absolute() or PureWindowsPath(rel).drive:
        raise ValueError(f"Expected relative path: {rel}")
    parts = rel.replace("\\", "/").split("/")
    if any(part in ("", "..") or ":" in part for part in parts):
        raise ValueError(f"Invalid path: {rel}")
    path = root.joinpath(*parts)
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"Path escapes root: {rel}")
    return path


SKIP = {".git", "__pycache__", ".venv", "node_modules"}
GENERATED = {".aux", ".toc", ".lof", ".lot", ".log", ".blg", ".bbl", ".bcf", ".run.xml",
             ".out", ".fls", ".fdb_latexmk", ".synctex.gz", ".idx", ".ilg", ".ind",
             ".nav", ".snm", ".vrb", ".glo", ".gls", ".glg", ".acn", ".acr", ".alg",
             ".dvi", ".xdv", ".bbl-SAVE-ERROR", ".auxlock"}


def tree(root, exclude=()):
    root = Path(root).resolve()
    excluded = {Path(p).resolve() for p in exclude}
    for current, dirs, names in os.walk(root):
        folder = Path(current)
        dirs[:] = sorted(name for name in dirs if name not in SKIP
                         and (folder / name).resolve() not in excluded
                         and not (folder / name).is_symlink()
                         and not (folder / name / ".tex-evidence-record").exists())
        for name in sorted(names):
            path = folder / name
            if path.is_file() and not path.is_symlink() and path.resolve() not in excluded:
                yield path


def inventory(root, files):
    return {p.relative_to(root).as_posix(): sha(p) for p in files}


def mask(value):
    return re.sub(r"[^\n]", " ", value)


def clean(text):
    return _TEX_MASK.sub(lambda m: m.group() if m.lastgroup == "escaped" else mask(m.group()), text)


_TEX_MASK = re.compile(
    r"(?P<escaped>\\[%\\])|"
    r"(?P<literal>\\begin\s*\{(?P<env>verbatim\*?|Verbatim|lstlisting|minted)\}"
    r"[\s\S]*?\\end\s*\{(?P=env)\})|"
    r"(?P<inline>\\verb\*?(?P<delimiter>[^\sA-Za-z])[^\n]*?(?P=delimiter))|"
    r"(?P<comment>%[^\n]*)"
)


def group(text, pos):
    """Return group content and end offset for a braced or bracket argument."""
    opening = text[pos]
    stack = ["}" if opening == "{" else "]"]
    index = pos + 1
    while index < len(text):
        char = text[index]
        if char == "\\" and index + 1 < len(text):
            index += 2
            continue
        if char == stack[-1]:
            stack.pop()
            if not stack:
                return text[pos + 1:index], index + 1
        elif char == "{" or (char == "[" and stack[-1] == "]"):
            stack.append("}" if char == "{" else "]")
        index += 1
    raise Review("Unclosed TeX argument")


REFS = {"ref", "eqref", "autoref", "pageref", "cref", "Cref", "vref", "nameref"}
CITES = {"cite", "nocite", "citet", "citep", "citeauthor", "citeyear", "parencite",
         "textcite", "autocite", "footcite", "smartcite", "cites", "parencites",
         "textcites", "autocites", "footcites", "citealt", "citealp", "supercite",
         "fullcite", "Cite", "Citep", "Citet", "Parencite", "Textcite"}
MULTICITES = {"cites", "parencites", "textcites", "autocites", "footcites"}
INCLUDES = {"input", "include", "subfile"}
CLASSES = {"documentclass", "LoadClass", "LoadClassWithOptions"}
PACKAGES = {"usepackage", "RequirePackage", "RequirePackageWithOptions"}
BIBS = {"bibliography", "addbibresource"}
INTEREST = (REFS | CITES | INCLUDES | CLASSES | PACKAGES | BIBS |
            {"label", "bibitem", "caption", "section", "subsection", "subsubsection", "chapter",
             "part", "begin", "end", "externaldocument", "printindex", "printglossary",
             "printglossaries", "includegraphics"})


def commands(text, names=INTEREST):
    token = re.compile(r"\\([A-Za-z@]+)\*?|\\[\s\S]")
    text = clean(text)
    for hit in token.finditer(text):
        name = hit[1]
        if name not in names:
            continue
        position = hit.end()
        args = []
        maximum = None if name in MULTICITES else 1
        while maximum is None or len(args) < maximum:
            while position < len(text) and text[position].isspace():
                position += 1
            if position == len(text):
                break
            char = text[position]
            if char not in "[{":
                if name == "input" and not args:
                    bare = re.match(r"[^\\\s{}%]+", text[position:])
                    if bare:
                        args.append(bare[0])
                        position += len(bare[0])
                break
            try:
                value, position = group(text, position)
            except Review:
                break
            if char == "{":
                args.append(value)
        yield {"type": name, "args": args, "line": text.count("\n", 0, hit.start()) + 1,
               "offset": hit.start(), "end": position,
               "declaration": text[hit.start():position].strip()}


def magic(text):
    return {("program" if key in ("program", "ts-program") else key): value.strip()
            for key, value in re.findall(
                r"(?im)^\s*%\s*!\s*TeX\s+(root|program|TS-program)\s*=\s*(.+)$", text[:5000]
            ) for key in [key.lower()]}


def literal(value):
    return bool(re.fullmatch(r"[\w .:/@+\-]+", value))


def resolve(root, cwd, origin, value, extension):
    value = value.strip()
    if not literal(value):
        return None
    name = Path(value)
    if extension and not name.suffix:
        name = name.with_suffix(extension)
    for base in (cwd, origin.parent):
        path = (base / name).resolve()
        if path.is_relative_to(root) and path.is_file():
            return path
    return None


def scan(root, cwd, main):
    files, all_commands, edges, missing, manual = {}, [], [], [], []
    pending = [main]
    while pending:
        path = pending.pop()
        rel = path.relative_to(root).as_posix()
        if rel in files:
            continue
        files[rel] = read(path)
        for cmd in commands(files[rel]):
            item = dict(cmd, file=rel)
            all_commands.append(item)
            name = item["type"]
            if name == "externaldocument":
                manual.append(dict(item, reason="Check external AUX identity and reference prefix"))
            if name not in INCLUDES | CLASSES | PACKAGES | BIBS:
                continue
            ext = ".tex" if name in INCLUDES else ".cls" if name in CLASSES else ".sty" if name in PACKAGES else ".bib"
            for value in (item["args"][0].split(",") if item["args"] else [""]):
                if not literal(value.strip()):
                    manual.append(dict(item, reason="Dynamic input or bibliography declaration"))
                    continue
                target = resolve(root, cwd, path, value, ext)
                if target:
                    edges.append(dict(item, target=target.relative_to(root).as_posix()))
                    if ext != ".bib":
                        pending.append(target)
                elif ext in (".tex", ".bib"):
                    missing.append(dict(item, input=value, extension=ext))
        if re.search(r"\\(?:if[a-zA-Z]*|csname|def|newcommand)\b", clean(files[rel])):
            manual.append({"file": rel, "reason": "Conditional or dynamic TeX may change static analysis"})
    return {"main": main.relative_to(root).as_posix(), "files": files, "commands": all_commands,
            "include_edges": edges, "missing_inputs": missing, "manual": manual}


def inspect(root, cwd):
    candidates = []
    included = set()
    for path in tree(root):
        if path.suffix.lower() not in {".tex", ".ltx"}:
            continue
        text = read(path)
        declarations = list(commands(text, CLASSES | INCLUDES))
        classes = [i["args"][0] for i in declarations if i["type"] == "documentclass" and i["args"]]
        hints = magic(text)
        if classes or hints.get("root"):
            candidates.append({"main": path.relative_to(root).as_posix(), "classes": classes, "magic": hints})
    for item in candidates:
        path = root / item["main"]
        hinted = item["magic"].get("root")
        target = resolve(root, cwd, path, hinted, ".tex") if hinted else None
        item["root_candidate"] = target.relative_to(root).as_posix() if target else None
        if item["classes"]:
            linked = scan(root, cwd, path)
            item["reachable_sources"] = sorted(linked["files"])
            included.update(root / edge["target"] for edge in linked["include_edges"]
                            if edge["type"] in INCLUDES and edge["target"] != item["main"])
    for item in candidates:
        path = root / item["main"]
        item["included"] = path in included
    return candidates


def select(root, cwd, explicit):
    if explicit:
        path = within(root, explicit)
        if not path.is_file():
            raise ValueError(f"Main file missing: {explicit}")
        return path
    candidates = inspect(root, cwd)
    independent = {c["main"] for c in candidates if c["classes"] and not c["included"]}
    hinted = {c["root_candidate"] for c in candidates if c["root_candidate"]}
    choices = (independent & hinted) or independent or hinted
    if len(choices) != 1:
        raise ValueError(f"Specify --main after inspecting the task template. Candidates: {candidates}")
    return root / choices.pop()
