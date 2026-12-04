"""Associate source declarations with the final recorder and auxiliary files."""
from collections import defaultdict
from pathlib import Path
import re

import citations
from tex_source import CITES, REFS, Review, clean, commands, group, normalized, ws

FLOATS = {"table", "table*", "figure", "figure*"}
MATH = {"equation", "align", "gather", "multline", "flalign", "alignat"}
HEADINGS = {"section", "subsection", "subsubsection", "chapter", "part"}


def decoded(path):
    return path.read_text(encoding="utf-8-sig", errors="replace")


def recorder(fls, cwd):
    if not fls.is_file():
        return [], []
    actual_cwd = cwd
    inputs, outputs = set(), set()
    for line in decoded(fls).splitlines():
        tag, _, value = line.partition(" ")
        if tag == "PWD" and Path(value).is_absolute():
            actual_cwd = Path(value)
        elif tag in ("INPUT", "OUTPUT"):
            path = (actual_cwd / value.strip('"')).resolve()
            (inputs if tag == "INPUT" else outputs).add(path)
    return sorted(inputs), sorted(outputs)


def read_aux(start, cwd, boundary):
    labels, cites, visited = defaultdict(list), {}, set()
    pending = [start]
    while pending:
        path = pending.pop().resolve()
        if path in visited or not path.is_relative_to(boundary) or not path.is_file():
            continue
        visited.add(path)
        for line in decoded(path).splitlines():
            include = re.match(r"\\@input\{([^{}]+)\}", line)
            if include:
                pending.append(cwd / include[1])
                continue
            hit = re.match(r"\\(newlabel|bibcite)\{([^{}]+)\}(\{.*)$", line)
            if not hit:
                continue
            try:
                body, _ = group(hit[3], 0)
                if hit[1] == "bibcite":
                    cites[hit[2]] = body
                    continue
                values = []
                offset = 0
                while offset < len(body) and body[offset] == "{":
                    value, offset = group(body, offset)
                    values.append(value)
                values += [None] * (4 - len(values))
                labels[hit[2]].append({"number": values[0], "printed_page": values[1],
                                       "title": values[2], "destination": values[3],
                                       "aux": path.relative_to(boundary).as_posix()})
            except Review:
                continue
    return dict(labels), cites, visited


def context_at(text, start, end):
    # TeX sentences can be wrapped across multiple lines.
    before = list(re.finditer(r"(?<=[.!?。！？])\s+|\n\s*\n", text[max(0, start - 500):start]))
    left = max(0, start - 500) + (before[-1].end() if before else 0)
    after = re.search(r"(?<=[.!?。！？])\s+|\n\s*\n", text[end:end + 500])
    right = end + after.start() if after else end + 500
    return ws(text[left:right])


def objects(files):
    hosts, calls = defaultdict(list), []
    for file, text in files.items():
        text = clean(text)
        items = list(commands(text))
        envs = []
        heading = None
        for index, item in enumerate(items):
            name = item["type"]
            if not item["args"]:
                continue
            value = item["args"][0]
            base = {"file": file, "line": item["line"]}
            if name == "begin":
                envs.append((value, index))
            elif name == "end":
                nearest = next((i for i in reversed(range(len(envs))) if envs[i][0] == value), None)
                if nearest is not None:
                    del envs[nearest:]
            elif name in HEADINGS:
                heading = dict(base, kind="section", identity=value, heading_type=name)
            elif name == "label":
                owner = next((pair for pair in reversed(envs) if pair[0] in FLOATS | MATH), None)
                host = dict(heading) if heading else dict(base, kind=None, identity="")
                if owner:
                    env, source_index = owner
                    start = items[source_index]
                    end = next((c for c in items[index + 1:] if c["type"] == "end" and c["args"] == [env]), None)
                    surrounding = text[start["end"]:end["offset"]] if end else ""
                    if env in FLOATS:
                        captions = [c["args"][0] for c in items[source_index + 1:index]
                                    if c["type"] == "caption" and c["args"]]
                        identity = captions[-1] if len(captions) == 1 else ""
                        kind = env.rstrip("*")
                    else:
                        identity = re.sub(r"\\label\s*\{[^{}]+\}", "", surrounding)
                        kind = "equation"
                    host = {"kind": kind, "identity": ws(identity), "line": start["line"], "file": file}
                hosts[value.strip()].append(dict(host, label_line=item["line"]))
            elif name in REFS | CITES:
                calls.append(dict(item, **base, context=context_at(text, item["offset"], item["end"])))
    return dict(hosts), calls


def math_identity(value):
    return re.sub(r"\s+|(?<!\\)&|\\(?:qquad|quad|,|:|;|!)(?![A-Za-z])|\\\\",
                  "", value)


def verify(spec, hosts, calls, labels):
    key = spec["key"]
    link = hosts.get(key, [])
    final = labels.get(key, [])
    invoking = [c for c in calls if c["type"] in REFS and key in citations.keys(c)]
    result = {"key": key, "type": "object", "hosts": link, "aux": final, "calls": invoking}
    if len(link) != 1 or len(final) != 1:
        return dict(result, status="mismatch", reason="Expected one loaded label and one final auxiliary entry")
    host = link[0]
    kind = spec["kind"]
    convert = math_identity if kind == "equation" else normalized
    if host["kind"] != kind:
        return dict(result, status="mismatch", reason="Label resolved to a different host type")
    if not host["identity"]:
        return dict(result, status="unverified", reason="Host identity needs review of caption placement or formula")
    actual_identity = convert(host["identity"])
    if "identity_equals" in spec:
        correct = convert(spec["identity_equals"]) == actual_identity
    else:
        correct = convert(spec["identity_contains"]) in actual_identity
    if not correct:
        return dict(result, status="mismatch", reason="Label resolved to a different scientific object")
    if spec.get("call_file") or spec.get("call_contains"):
        if not any((not spec.get("call_file") or c["file"] == spec["call_file"])
                   and (not spec.get("call_contains")
                        or normalized(spec["call_contains"]) in normalized(c["context"])) for c in invoking):
            return dict(result, status="mismatch", reason="The required reference sentence does not call this label")
    return dict(result, status="match", number=final[0]["number"],
                printed_page=final[0]["printed_page"])


def compare(previous, current):
    outcomes = []
    for key in sorted(set(previous) | set(current)):
        old, new = previous.get(key), current.get(key)
        if old == new:
            continue
        if new is None or old is None:
            change = "added" if old is None else "missing"
        elif [(h["kind"], h["identity"]) for h in old["hosts"]] != [
                (h["kind"], h["identity"]) for h in new["hosts"]]:
            change = "host_identity_changed"
        elif old["call_contexts"] != new["call_contexts"]:
            change = "call_changed"
        elif old["hosts"] != new["hosts"]:
            change = "host_moved"
        else:
            change = "number_or_page_changed"
        outcomes.append({"key": key, "change": change, "before": old, "after": new})
    return outcomes


def snapshot(hosts, calls, labels):
    return {key: {"hosts": hosts.get(key, []),
                  "call_contexts": [{"file": c["file"], "text": c["context"]} for c in calls
                                    if c["type"] in REFS and key in citations.keys(c)],
                  "labels": labels.get(key, [])}
            for key in sorted(hosts.keys() | labels.keys())}
