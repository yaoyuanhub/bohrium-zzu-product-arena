"""Read the citation-relevant structure of a self-contained TeX document."""
import re

from common import Problem

CONTROL = re.compile(r"\\(begin|end|usepackage|RequirePackage|addbibresource|addglobalbib|addsectionbib|bibliography|printbibliography|newrefsection|newrefsegment|nocite|cite|parencite|textcite|autocite)(?![A-Za-z@])")
DEFINITIONS = re.compile(r"\\(?:newcommand|renewcommand|providecommand|DeclareRobustCommand|NewDocumentCommand|RenewDocumentCommand|def|gdef|edef|xdef)(?![A-Za-z@])\*?")


def balanced(text, start):
    opening = text[start:start+1]
    if opening not in {"{", "["}:
        return "", start
    closing = "}" if opening == "{" else "]"
    stack, i = [closing], start+1
    while i < len(text):
        token = text[i]
        if token == "\\":
            i += 2
            continue
        if token == stack[-1]:
            stack.pop()
            if not stack:
                return text[start+1:i], i+1
        elif token == "{" or token == "[" and stack[-1] == "]":
            stack.append("}" if token == "{" else "]")
        i += 1
    raise Problem("Unbalanced TeX command argument")


def gap(text, offset):
    match = re.compile(r"\s*").match(text, offset)
    return match.end()


def masked(text):
    buffer = list(text)

    def hide(start, end):
        buffer[start:end] = [" " if char not in "\r\n" else char for char in buffer[start:end]]

    # A percent sign starts a comment after an even count of preceding escapes.
    ignored = re.compile(r"\\begin\{(verbatim\*?|lstlisting|minted)\}[\s\S]*?\\end\{\1\}|\\verb\*?([^\w\s]).*?\2|%[^\n]*")
    for match in ignored.finditer(text):
        if match[0].startswith("%"):
            index = match.start()-1
            while index >= 0 and text[index] == "\\":
                index -= 1
            if (match.start()-index-1) % 2:
                continue
        hide(*match.span())
    visible = "".join(buffer)
    for match in DEFINITIONS.finditer(visible):
        cursor = gap(visible, match.end())
        if visible[cursor:cursor+1] == "{":
            _, cursor = balanced(visible, cursor)
        else:
            command = re.compile(r"\\[A-Za-z@]+").match(visible, cursor)
            if not command:
                continue
            cursor = command.end()
        cursor = gap(visible, cursor)
        if re.match(r"\\[egx]?def", match[0]):
            body = visible.find("{", cursor)
            if body >= 0:
                cursor = body
        while visible[cursor:cursor+1] == "[":
            _, cursor = balanced(visible, cursor)
            cursor = gap(visible, cursor)
        if visible[cursor:cursor+1] == "{":
            _, cursor = balanced(visible, cursor)
            if "DocumentCommand" in match[0] and visible[gap(visible, cursor):gap(visible, cursor)+1] == "{":
                _, cursor = balanced(visible, gap(visible, cursor))
            hide(match.start(), cursor)
    return "".join(buffer)


def parse(text):
    visible = masked(text)
    package, resources, boundaries, printed, citations, special = [], [], [], [], [], []
    sections, stack = [], []
    segment_counts = {}
    position = 0
    for match in CONTROL.finditer(visible):
        if match.start() < position or match.start() and visible[match.start()-1] == "\\":
            continue
        name = match[1]
        cursor = gap(visible, match.end())
        options = []
        while visible[cursor:cursor+1] == "[":
            option, cursor = balanced(visible, cursor)
            options.append(option.strip())
            cursor = gap(visible, cursor)
        arg, end = balanced(visible, cursor) if visible[cursor:cursor+1] == "{" and name not in {"printbibliography", "newrefsection", "newrefsegment"} else ("", cursor)
        position = max(match.end(), end)
        section = next((row for label, row in reversed(stack) if label == "refsection"), None)
        segment = next((row for label, row in reversed(stack) if label == "refsegment"), None)
        current = section["scope"] if section else "main"
        if name in {"usepackage", "RequirePackage"} and "biblatex" in [v.strip() for v in arg.split(",")]:
            package.append({"start": match.start(), "end": end, "options": options})
        elif name in {"addbibresource", "addglobalbib", "addsectionbib", "bibliography"}:
            resources.append({"command": name, "file": arg.strip(), "start": match.start(), "end": end, "options": options})
        elif name in {"begin", "end"} and arg == "document":
            boundaries.append({"kind": name, "start": match.start(), "end": end})
        elif name in {"begin", "end"} and arg in {"refsection", "refsegment"}:
            if name == "begin":
                local_start = gap(visible, end)
                if visible[local_start:local_start+1] == "[":
                    local_resource, end = balanced(visible, local_start)
                    options.append(local_resource)
                    position = end
                if arg == "refsection" and stack or arg == "refsegment" and segment:
                    raise Problem("Nested TeX refsection or refsegment is ambiguous")
                if arg == "refsection":
                    row = {"scope": f"refsection-{1+sum(x['kind'] == arg for x in sections)}"}
                else:
                    segment_counts[current] = segment_counts.get(current, 0) + 1
                    row = {"scope": current, "segment": segment_counts[current]}
                row.update(kind=arg, start=match.start(), body=[end, None], options=options)
                stack.append((arg, row))
                sections.append(row)
            else:
                if not stack or stack[-1][0] != arg:
                    raise Problem("Unmatched BibLaTeX section boundary")
                _, row = stack.pop()
                row["body"][1] = match.start()
                row["end"] = end
        elif name == "printbibliography":
            override = next((int(found[1]) for value in options if (found := re.search(r"(?:^|,)\s*section\s*=\s*(\d+)", value))), None)
            target_scope = current if override is None else "main" if override == 0 else f"refsection-{override}"
            target_segment = next((int(found[1]) for value in options if (found := re.search(r"(?:^|,)\s*segment\s*=\s*(\d+)", value))), None)
            printed.append({"scope": target_scope, "segment": target_segment,
                            "options": options, "start": match.start()})
        elif name in {"newrefsection", "newrefsegment"}:
            special.append({"command": name, "start": match.start()})
        else:
            if name in {"cite", "parencite", "textcite", "autocite", "nocite"}:
                citations.append({"scope": current, "start": match.start(), "end": end, "command": name,
                                  "segment": segment["segment"] if segment else None,
                                  "keys": [key.strip() for key in arg.split(",") if key.strip()], "options": options})
    if stack:
        raise Problem("Unclosed BibLaTeX section or segment")
    return {"biblatex": bool(package or printed or any(row["command"] == "addbibresource" for row in resources)),
            "packages": package, "resources": resources, "boundaries": boundaries,
            "sections": sections, "prints": printed, "citations": citations, "special": special}


def segment_scope(row):
    return f"{row['scope']}-segment-{row['segment']}"


def selected_segments(info, settings):
    requested = (settings or {}).get("segment_scopes", [])
    if not requested:
        return {}
    if (not isinstance(requested, list) or any(not isinstance(name, str) for name in requested)
            or len(requested) != len(set(requested))):
        raise Problem("Explicit BibLaTeX segment scopes require a list of unique scope names")
    declared = {segment_scope(row): row for row in info["sections"] if row["kind"] == "refsegment"}
    if not set(requested) <= declared.keys():
        raise Problem("An explicitly selected BibLaTeX segment scope is missing")
    options = ",".join(option for pkg in info["packages"] for option in pkg["options"])
    if not re.search(r"(?:^|,)\s*defernumbers\s*=\s*true\b", options, re.I):
        raise Problem("Independent BibLaTeX segment numbering requires defernumbers=true")
    for name in requested:
        printers = [row for row in info["prints"] if segment_scope(row) == name]
        if len(printers) != 1 or not re.search(r"(?:^|,)\s*resetnumbers(?:\s*=\s*true)?\s*(?:,|$)",
                                               ",".join(printers[0]["options"]), re.I):
            raise Problem(f"Independent segment {name} needs one targeted bibliography with resetnumbers=true")
    return {name: declared[name] for name in requested}


def with_resource(text, settings):
    info = parse(text)
    if info["special"] or any(row["options"] for row in info["sections"] if row["kind"] == "refsection"):
        raise Problem("Explicit BibLaTeX section resources or command-started sections need review")
    boundaries = info["boundaries"]
    if [row["kind"] for row in boundaries] != ["begin", "end"] or boundaries[0]["end"] > boundaries[1]["start"]:
        raise Problem("Expected one safe begin{document} and end{document} pair")
    resources = info["resources"]
    anchor = boundaries[0]["start"]
    if not resources:
        if len(info["packages"]) != 1 or not info["prints"] or info["packages"][0]["end"] > anchor:
            raise Problem("Cannot infer a safe preamble insertion point for a BibLaTeX resource")
        return text[:anchor] + "\\addbibresource{references.bib}\n" + text[anchor:]
    if len(resources) != 1 or resources[0]["command"] != "addbibresource":
        raise Problem("Multiple or locally scoped BibLaTeX resource declarations need review")
    row = resources[0]
    if row["end"] > anchor:
        raise Problem("BibLaTeX resource is outside the preamble")
    if row["file"] == "references.bib":
        return text
    if row["file"] != settings.get("replace") or row["options"]:
        raise Problem("Existing BibLaTeX resource has not been identified for replacement")
    return text[:row["start"]] + "\\addbibresource{references.bib}" + text[row["end"]:]
