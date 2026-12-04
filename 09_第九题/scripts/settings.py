"""Locate scoped settings and conservatively reconcile explicit overrides."""
import argparse
import csv
import re
from collections import defaultdict
from pathlib import Path

from common import (CONTROL, NUMBER, RUN_PATTERN, TABLES, TEXT, assignments, cli, escape,
                    inventory, lexical, load, positive, read_text, relative, scalar_text, table)

ALIASES = {"run_id": "run", "actual_run": "run", "stage": "phase",
           "role": "experiment_role", "artifact_id": "artifact", "dataset_split": "split",
           "model_version": "model_version", "trial": "trial"}
SCOPE = {"run", "phase", "group", "batch", "model", "version", "split", "subject",
         "artifact", "experiment_role", "model_version", "trial", "dataset", "seed"}
STATUS = {"status", "state"}
BLOCK = re.compile(
    r"(?i)\b(?:plan(?:ned|ning)?|propos\w*|hypothetical|illustrative|example|dry[ _-]?run|"
    r"queued?|start(?:ed|ing)?|launch(?:ed)?|failed?|abort\w*|cancel\w*|"
    r"cach\w*|reus\w*|would|will|requested|not|never)\b|拟议|拟覆盖|未执行|仅启动|排队|复用|示意")
VALUE = NUMBER + r"(?:\s*[A-Za-zµμ%][\wµμ%/·^-]*)?"
OVERRIDE = re.compile(r"\b(overrid(?:e|ing)|overrode)\s+([\w.-]+)\s+from\s+(" + VALUE +
                      r")\s+to\s+(" + VALUE + r")(?=\s|[,;.]|$)", re.I)
FLAG = re.compile(r"""(?:^|\s)--([\w.-]+)(?:=|\s+)("[^"]*"|'[^']*'|[^\s]+)""")
SECTION = re.compile(r"^\s*\[([^\[\]]+)\]\s*$")


def metadata(fields, inherited):
    values = dict(inherited)
    for key, value in fields.items():
        key = ALIASES.get(key, key)
        if key in SCOPE | STATUS and isinstance(value, (str, int, float)) and str(value).strip():
            values[key] = str(value).strip()
    return values


def record(key, raw, scope, file, at, quote, role=None):
    base = key.lower().replace("-", "_")
    prefix, _, suffix = base.partition("_")
    roles = {"configured": "configured", "effective": "effective", "default": "default",
             "planned": "planned", "requested": "requested"}
    translated = roles.get(prefix) if suffix else None
    status = {k: v for k, v in scope.items() if k in STATUS}
    item = {"key": key, "parameter": suffix if translated else base, "value": raw,
            "role": role or translated or "observed", "scope": {k: v for k, v in scope.items() if k not in STATUS},
            "status": status, "file": file, "at": at, "quote": quote}
    if BLOCK.search(" ".join(status.values())):
        item["review"] = "status does not establish actual use"
    return item


def json_items(value, file, pointer="", inherited=None):
    if isinstance(value, list):
        for i, item in enumerate(value):
            yield from json_items(item, file, pointer + "/" + str(i), inherited)
    elif isinstance(value, dict):
        scalar = {k: v for k, v in value.items() if not isinstance(v, (list, dict))}
        scope = metadata({k.lower(): v for k, v in scalar.items()}, inherited or {})
        for key, raw in value.items():
            child = pointer + "/" + escape(key)
            if isinstance(raw, (list, dict)):
                yield from json_items(raw, file, child, scope)
            elif ALIASES.get(key.lower(), key.lower()) not in SCOPE | STATUS:
                yield record(key, raw, scope, file, "J" + child, lexical(raw))


def file_items(path, file):
    suffix = path.suffix.lower()
    if suffix == ".json":
        yield from json_items(load(path), file)
        return
    if suffix in TABLES:
        header, data = table(path)
        for row, fields in data:
            scope = metadata({k.lower(): v for k, v in fields.items()}, {})
            for column, key in enumerate(header, 1):
                if fields[key] and ALIASES.get(key.lower(), key.lower()) not in SCOPE | STATUS:
                    yield record(key, fields[key], scope, file, "R%dC%d" % (row, column), fields[key])
        return
    context = {}
    for row, line in enumerate(read_text(path).splitlines(), 1):
        if line.lstrip().startswith(("#", "//", ";")):
            continue
        sec = SECTION.fullmatch(line)
        if sec:
            context = metadata(assignments(sec[1]), {"section": sec[1]})
            continue
        fields = assignments(line)
        flags = {k.lower().replace("-", "_"): v.strip("\"'") for k, v in FLAG.findall(line)}
        fields.update(flags)
        scope = metadata(fields, context)
        runs = re.findall(RUN_PATTERN, line)
        if len(set(runs)) == 1:
            scope["run"] = runs[0]
        at = "L" + str(row)
        matches = list(OVERRIDE.finditer(line))
        for match in matches:
            _, key, before, after = match.groups()
            item = record(key, after, scope, file, at, line, "override")
            item.update(configured=before, effective=after)
            if len(set(runs)) > 1 or BLOCK.search(line):
                item["review"] = "ambiguous, hypothetical or non-executing override"
            if any(not comparable(val) for val in (before, after)) or (
                    comparable(before) and comparable(after) and comparable(before)[0] != comparable(after)[0]):
                item["review"] = "override values need dimension or syntax review"
            yield item
        for key, raw in fields.items():
            if ALIASES.get(key, key) in SCOPE | STATUS:
                continue
            item = record(key, raw, scope, file, at, line)
            if len(set(runs)) > 1 or BLOCK.search(line):
                item["review"] = "multiple runs or non-executing context"
            yield item


def comparable(raw):
    try:
        return scalar_text(raw)
    except (ValueError, ArithmeticError):
        return None


def value_key(raw):
    return comparable(raw) or ("literal", lexical(raw))


def findings(candidates):
    buckets = defaultdict(list)
    for item in candidates:
        if "run" in item["scope"]:
            buckets[item["parameter"], tuple(sorted(item["scope"].items()))].append(item)
    results = []
    for (key, scope), items in sorted(buckets.items()):
        evidence = [{k: row[k] for k in ("file", "at", "quote", "role", "value")} for row in items]
        good = [i for i in items if "review" not in i]
        overrides = [i for i in good if i["role"] == "override"]
        transitions = {(value_key(i["configured"]), value_key(i["effective"])) for i in overrides}
        actual = {value_key(i["value"]) for i in good if i["role"] in {"effective", "observed"}}
        configured = {value_key(i["value"]) for i in good if i["role"] == "configured"}
        result = {"key": key, "scope": dict(scope), "evidence": evidence}
        if len(transitions) == 1:
            before, after = next(iter(transitions))
            if actual <= {after} and configured <= {before}:
                chosen = overrides[0]
                results.append(dict(result, status="logged_override",
                                    configured=chosen["configured"], effective=chosen["effective"],
                                    override={k: chosen[k] for k in ("file", "at", "quote")}))
                continue
        if transitions or len(actual) > 1 or len(configured) > 1 or (
                actual and configured and actual != configured):
            results.append(dict(result, status="unexplained_difference"))
        elif any(i["role"] == "override" for i in items):
            results.append(dict(result, status="needs_review",
                                reason="no applicable, dimensionally comparable override"))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("--file", action="append", default=[])
    parser.add_argument("--key", action="append", default=[])
    parser.add_argument("--exclude", action="append", default=[])
    parser.add_argument("--limit", type=positive, default=250)
    args = parser.parse_args()
    excluded = CONTROL.union(args.exclude)
    catalog, issues = inventory(args.root, excluded)
    names = args.file or [row["file"] for row in catalog if row["kind"] == "text"]
    candidates = []
    for name in dict.fromkeys(names):
        if name in excluded:
            issues.append({"file": name, "error": "excluded control file"})
            continue
        try:
            path = relative(args.root, name)
            if path.suffix.lower() not in TEXT:
                raise ValueError("use a native reader for this format")
            candidates.extend(item for item in file_items(path, name)
                              if not args.key or any(k.lower() in (item["key"].lower(), item["parameter"])
                                                     for k in args.key))
        except (OSError, ValueError, TypeError, csv.Error) as exc:
            issues.append({"file": name, "error": str(exc)})
    return {"candidates": candidates[:args.limit], "scope_findings": findings(candidates),
            "issues": issues, "omitted": max(0, len(candidates) - args.limit)}, 3 if issues else 0


if __name__ == "__main__":
    raise SystemExit(cli(main))
