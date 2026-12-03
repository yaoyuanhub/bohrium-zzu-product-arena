"""Read ordinary LaTeX source without expanding author macros. Locations stay source-relative."""
import bisect
from pathlib import Path
import re


VERBATIM = re.compile(
    r"(?P<comment>(?<!\\)(?:\\\\)*%[^\n]*)|"
    r"\\verb\*?(?P<delim>[^a-zA-Z\s]).*?(?P=delim)|"
    r"\\begin\s*\{(?P<env>verbatim\*?|Verbatim|lstlisting|minted|comment)\}.*?"
    r"\\end\s*\{(?P=env)\}", re.S)
COMMAND = re.compile(r"\\([a-zA-Z@]+)\*?")
TOKENS = re.compile(r"\\(?:begin|end|caption(?:of)?|label|chapter|section|subsection|"
                    r"subsubsection|(?:[cC]|auto|eq|name|page)?ref|[cC]refrange|vref|cref|Cref)"
                    r"(?![a-zA-Z@])\*?")
MATH = {"equation", "align", "alignat", "gather", "multline", "flalign", "eqnarray"}
RELATED = {"table", "figure", "subtable", "subfigure", "longtable", "algorithm", "listing"}


def visible(raw):
    def blank(match):
        # Preserve paired backslashes before a comment (e.g. a tabular row break).
        part = match.group()
        keep = part.index("%") if match.group("comment") else 0
        return part[:keep] + re.sub(r"[^\n]", " ", part[keep:])
    return VERBATIM.sub(blank, raw)


def group(raw, pos, opening="{", closing="}"):
    while pos < len(raw) and raw[pos].isspace():
        pos += 1
    if pos == len(raw) or raw[pos] != opening:
        return None, pos
    start, level = pos + 1, 1
    pos += 1
    while pos < len(raw):
        ch = raw[pos]
        if ch == "\\":
            pos += 2
            continue
        if ch == opening:
            level += 1
        elif ch == closing:
            level -= 1
            if level == 0:
                return raw[start:pos], pos + 1
        pos += 1
    return None, start - 1


def compact(value):
    return " ".join(value.split())


def candidates(root):
    root = Path(root).resolve()
    files = sorted(p for p in root.rglob("*.tex") if not any(
        n.startswith(".") for n in p.relative_to(root).parts))
    rows, included, hints = [], set(), set()
    recipes = [p.name for p in root.iterdir() if p.is_file() and
               p.name.lower() in {"latexmkrc", ".latexmkrc", "makefile", "00readme.json", "00readme.anc"}]
    for path in files:
        raw = path.read_bytes().decode("utf-8", "replace")
        active = visible(raw)
        hint = re.search(r"(?im)^\s*%\s*!TeX\s+root\s*=\s*(.+?)\s*$", raw)
        if hint:
            hints.add((path.parent / hint[1].strip('"')).resolve())
        for inc in re.finditer(r"\\(?:input|include|subfile)\s*\{([^{}\\]+)\}", active):
            target = Path(inc[1].strip())
            if not target.suffix:
                target = target.with_suffix(".tex")
            included.update(((part / target).resolve() for part in (path.parent, root)))
        cls = re.search(r"\\documentclass\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}", active)
        if cls:
            engine = re.search(r"(?im)^\s*%\s*!TeX\s+program\s*=\s*([\w-]+)", raw)
            title = re.search(r"\\title\s*\{", active)
            rows.append({"main": path.relative_to(root).as_posix(), "class": cls[1],
                         "title": compact(group(active, title.end()-1)[0] or "")[:150] if title else "",
                         "engine_hint": engine[1].lower() if engine else None})
    for row in rows:
        path = root / row["main"]
        row.update(root_hint=path in hints, included=path in included,
                   subsidiary=row["class"] in {"subfiles", "standalone"} and path in included,
                   recipe_files=sorted(recipes))
    return rows


def scan(raw, filename):
    active = visible(raw)
    newlines = [m.start() for m in re.finditer("\n", active)]
    stack, objects, calls = [], {}, {}
    section = ""
    for tok in TOKENS.finditer(active):
        cmd = tok.group()[1:].rstrip("*")
        pos = tok.end()
        _, skip = group(active, pos, "[", "]")
        arg, end = group(active, skip)
        if arg is None:
            continue
        if cmd == "begin":
            stack.append({"env": arg, "start": end, "caption": ""})
        elif cmd == "end":
            if stack and stack[-1]["env"] == arg:
                stack.pop()
        elif cmd in {"chapter", "section", "subsection", "subsubsection"}:
            section = compact(arg)
        elif cmd in {"caption", "captionof"}:
            host = next((s for s in reversed(stack) if s["env"].rstrip("*") in RELATED), None)
            if host and cmd == "caption":
                host["caption"] = compact(arg)
        else:
            line = bisect.bisect_left(newlines, tok.start())
            lo = newlines[line-1]+1 if line else 0
            hi = newlines[line] if line < len(newlines) else len(active)
            here = {"file": filename, "line": line+1}
            if cmd != "label":
                keys = arg.split(",")
                if cmd.lower() == "crefrange":
                    last, _ = group(active, end)
                    if last:
                        keys.append(last)
                here["text"] = compact(active[lo:hi])[:600]
                for key in keys:
                    calls.setdefault(key.strip(), []).append(here)
                continue
            host = next((s for s in reversed(stack) if s["env"].rstrip("*") in MATH | RELATED), None)
            kind = host["env"].rstrip("*") if host else (stack[-1]["env"] if stack else "")
            identity = host["caption"] if host else ""
            if host and kind in MATH:
                stop = active.find(r"\end{" + host["env"] + "}", end)
                if stop >= 0:
                    # Inside an aligned/split subenvironment a row is only a candidate.
                    before = active[host["start"]:tok.start()]
                    after = active[end:stop]
                    if kind in {"align", "alignat", "gather", "flalign", "eqnarray"}:
                        before = before.rsplit(r"\\", 1)[-1]
                        after = after.split(r"\\", 1)[0]
                    identity = re.sub(r"\s+|&|\\(?:notag|nonumber)\b", "", before + after)
            if kind == "document":
                kind, identity = "heading", section
            here.update(kind=kind, identity=identity, section=section)
            objects.setdefault(arg, []).append(here)
    return objects, calls
