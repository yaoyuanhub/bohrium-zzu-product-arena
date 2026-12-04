"""Locate scoped settings and conservatively reconcile explicit overrides."""
import argparse
import csv
import re
from collections import defaultdict
from common import (ASSIGNMENT, InputFiles, MAX_SCAN, NUMBER, RUN_PATTERN, TABLES, TEXT, assignments,
                    cli, escape, inventory, lexical, load, positive, scalar_text, table, text_lines)

ALIASES = {"run_id": "run", "actual_run": "run", "stage": "phase",
           "role": "experiment_role", "artifact_id": "artifact", "dataset_split": "split",
           "target": "artifact", "target_id": "artifact", "source_run": "source_run"}
SCOPE = {"run", "phase", "group", "batch", "model", "version", "split", "subject",
         "artifact", "experiment_role", "model_version", "trial", "dataset", "seed", "source_run"}
STATUS = {"status", "state", "event", "action"}
CONFIG = {".ini", ".cfg", ".toml", ".yaml", ".yml"}
ROLES = {"configured": "configured", "effective": "effective", "default": "default",
         "planned": "planned", "requested": "requested", "measured": "measured", "derived": "derived"}
BLOCK = re.compile(
    r"(?i)\b(?:plan(?:ned|ning)?|propos\w*|hypothetical|illustrative|example|dry[ _-]?run|"
    r"queued?|start(?:ed|ing)?|launch(?:ed)?|failed?|abort\w*|cancel\w*|"
    r"cach\w*|reus\w*|would|will|requested|not|never)\b|拟议|拟覆盖|未执行|仅启动|排队|复用|示意")
VALUE = NUMBER + r"(?:\s*[A-Za-zµμ%][\wµμ%/·^-]*)?"
OVERRIDE = re.compile(r"\b(overrid(?:e|ing)|overrode)\s+([\w.-]+)(?:\s+from\s+|\s*:\s*)(" + VALUE +
                      r")\s*(?:\bto\b|→|->)\s*(" + VALUE + r")(?=\s|[,;.]|$)", re.I)
ACTUAL = re.compile(r"(?i)\b(?:completed|finished|applied|executed|recorded|succeeded|success)\b|已执行|已完成|已生效")
FLAG = re.compile(r"""(?:^|\s)--([\w.-]+)(?:=|\s+)("[^"]*"|'[^']*'|[^\s]+)""")
SECTION = re.compile(r"^\s*\[([^\[\]]+)\]\s*$")
HEADER_UNIT = re.compile(r"[\[(]([^()\[\]]+)[)\]]$")
NUMERIC = re.compile(r"^(" + NUMBER + r")\s*(.*)$")
MAX_QUOTE = 320


def metadata(fields, inherited):
    values = dict(inherited)
    for key, value in fields.items():
        key = ALIASES.get(key, key)
        if key in SCOPE | STATUS and isinstance(value, (str, int, float)) and str(value).strip():
            values[key] = str(value).strip()
    return values


def record(key, raw, scope, file, at, quote, fallback="observed", start=0):
    base = key.lower().replace("-", "_")
    prefix, _, suffix = base.partition("_")
    translated = ROLES.get(prefix) if suffix else None
    header = HEADER_UNIT.search(key)
    numeric = NUMERIC.fullmatch(lexical(raw).strip())
    unit = (numeric[2] or (header[1] if header else "")) if numeric else None
    status = {k: v for k, v in scope.items() if k in STATUS}
    begin = 0 if len(quote) <= MAX_QUOTE else max(0, start - MAX_QUOTE // 3)
    excerpt = quote[begin:begin + MAX_QUOTE]
    item = {"key": key, "parameter": suffix if translated else base, "value": raw,
            "unit": unit, "role": translated or fallback,
            "scope": {k: v for k, v in scope.items() if k not in STATUS},
            "status": status, "file": file, "at": at, "quote": excerpt}
    if len(quote) > len(excerpt):
        item.update(quote_column=begin + 1, quote_omitted=len(quote) - len(excerpt))
    if "run" not in scope:
        item["scope_note"] = "no explicit run; establish identity from the source before comparing"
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
    if suffix in TABLES | {".json"} and path.stat().st_size > MAX_SCAN:
        raise ValueError("large structured source; locate its row or JSON Pointer with evidence.py read --at")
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
    for row, line in enumerate(text_lines(path), 1):
        if line.lstrip().startswith(("#", "//", ";")):
            continue
        sec = SECTION.fullmatch(line)
        if sec:
            context = metadata(assignments(sec[1]), {"section": sec[1]})
            continue
        flags = list(FLAG.finditer(line))
        spans = [flag.span(1) for flag in flags]
        matches = list(OVERRIDE.finditer(line))
        entries = [(m, False) for m in ASSIGNMENT.finditer(line)
                   if m.span(1) not in spans and not any(o.start() <= m.start() < o.end() for o in matches)]
        entries.extend((m, True) for m in flags)
        fields = {m[1].lower().replace("-", "_"): m[2].strip("\"'") for m, _ in entries}
        scope = metadata(fields, context)
        runs = re.findall(RUN_PATTERN, line)
        if len(set(runs)) == 1:
            scope["run"] = runs[0]
        at = "L" + str(row)
        for match in matches:
            _, key, before, after = match.groups()
            item = record(key, after, scope, file, at, line, "override", match.start())
            item.update(role="override", configured=before, effective=after)
            if len(set(runs)) > 1 or BLOCK.search(line):
                item["review"] = "ambiguous, hypothetical or non-executing override"
            elif not scope.get("run") or not ACTUAL.search(" ".join(scope.get(k, "") for k in STATUS)):
                item["review"] = "missing explicit run or evidence of application"
            first, second = comparable(before), comparable(after)
            if first is None or second is None or first[0] != second[0]:
                item["review"] = "override values need dimension or syntax review"
            yield item
        for entry, is_flag in entries:
            key, raw = entry[1], entry[2].strip("\"'")
            normalized = key.lower().replace("-", "_")
            if ALIASES.get(normalized, normalized) in SCOPE | STATUS:
                continue
            fallback = "requested" if is_flag else "configured" if suffix in CONFIG else "observed"
            item = record(key, raw, scope, file, at, line, fallback, entry.start(1))
            if is_flag:
                item["role"] = "requested"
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


def findings(candidates, limit):
    buckets = defaultdict(list)
    for item in candidates:
        if "run" in item["scope"]:
            buckets[item["parameter"], tuple(sorted(item["scope"].items()))].append(item)
    results = []
    for (key, scope), items in sorted(buckets.items()):
        evidence = [{k: row[k] for k in ("file", "at", "quote", "role", "value", "unit",
                                        "quote_column", "quote_omitted", "review") if k in row}
                    for row in items[:limit]]
        good = [i for i in items if "review" not in i]
        overrides = [i for i in good if i["role"] == "override"]
        transitions = {(value_key(i["configured"]), value_key(i["effective"])) for i in overrides}
        actual = {value_key(i["value"]) for i in good if i["role"] in {"effective", "observed", "measured"}}
        configured = {value_key(i["value"]) for i in good if i["role"] == "configured"}
        result = {"key": key, "scope": dict(scope), "evidence": evidence,
                  "evidence_omitted": max(0, len(items) - limit)}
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
            results.append(dict(result, status="unexplained_difference",
                                reason="same explicit scope has competing actual, configured or transition values"))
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
    files = InputFiles(args.root, args.exclude)
    if args.file:
        names, issues = args.file, list(files.errors)
    else:
        catalog, issues = inventory(files)
        names = [row["file"] for row in catalog if row["kind"] == "text"]
    candidates = []
    for name in dict.fromkeys(names):
        try:
            path, control = files.classify(name)
            if control:
                raise ValueError("excluded control file")
            if path.suffix.lower() not in TEXT:
                raise ValueError("use a native reader for this format")
            for item in file_items(path, name):
                if args.key and not any(k.lower() in (item["key"].lower(), item["parameter"]) for k in args.key):
                    continue
                if len(lexical(item["value"])) > 1_000:
                    issues.append({"file": name, "at": item["at"],
                                   "error": "candidate value exceeds 1000 characters; read its exact source location"})
                    continue
                candidates.append(item)
        except (OSError, ValueError, TypeError, csv.Error) as exc:
            issues.append({"file": name, "error": str(exc)})
    scope_findings = findings(candidates, args.limit)
    omitted = max(0, len(candidates) - args.limit)
    findings_omitted = max(0, len(scope_findings) - args.limit)
    report = {"candidates": candidates[:args.limit], "scope_findings": scope_findings[:args.limit],
              "issues": issues, "omitted": omitted, "findings_omitted": findings_omitted}
    if omitted or findings_omitted or any(item["evidence_omitted"] for item in scope_findings):
        report["narrowing"] = "repeat --file or --key to narrow, or increase --limit"
    return report, 3 if issues else 0


if __name__ == "__main__":
    raise SystemExit(cli(main))
