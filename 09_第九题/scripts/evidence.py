"""Read exact source locations and audit an evidence ledger against a draft."""
import argparse
import re
from collections import Counter
from decimal import Decimal, localcontext
from pathlib import Path

from common import (NUMBER, TABLES, cli, decimal, lexical, load, pointer_tokens, pointer_value,
                    positive, quantity, read_text, relative, rows, text_lines)
from run_identity import attribution, mentions

LINE = re.compile(r"L([1-9]\d*)(?:-L([1-9]\d*))?")
CELL = re.compile(r"R([1-9]\d*)C([1-9]\d*)")
NUMBER_IN_TEXT = NUMBER.replace(r"\.\d*", r"\.\d+")
NUMBER_END = r"(?!\d|\.\d|[eE][+\-−]?\d)"
NUMBERS = re.compile(r"(?<![A-Za-z_\d.+\-−])(" + NUMBER_IN_TEXT + ")" + NUMBER_END)
LOCATIONS = (ValueError, OSError, TypeError, KeyError, IndexError)


def location(path, at, text=None):
    path = Path(path)
    text = read_text(path) if text is None else text
    if not isinstance(at, str):
        raise ValueError("source location must be a string")
    line = LINE.fullmatch(at)
    if line:
        lines = text.splitlines()
        start, end = int(line[1]), int(line[2] or line[1])
        if not start <= end <= len(lines):
            raise ValueError("line location out of range: " + at)
        quote = "\n".join(lines[start - 1:end])
        return {"at": at, "selected": quote, "context": quote}
    cell = CELL.fullmatch(at)
    if cell:
        if path.suffix.lower() not in TABLES:
            raise ValueError("cell location requires CSV or TSV")
        data = rows(path, text)
        row, col = int(cell[1]), int(cell[2])
        if not data or row > len(data) or col > len(data[row - 1]) or len(data[0]) != len(data[row - 1]):
            raise ValueError("cell location outside a rectangular logical row: " + at)
        header, record = data[0], data[row - 1]
        if len(set(header)) != len(header) or "" in header:
            raise ValueError("ambiguous table header: " + at)
        return {"at": at, "selected": record[col - 1], "context": "\n".join(
                "%s=%s" % pair for pair in zip(header, record)),
                "fields": dict(zip(header, record)), "header": header, "row": record,
                "column": header[col - 1]}
    if at == "J" or at.startswith("J/"):
        from common import escape, parse_json

        obj = parse_json(text)
        tokens = pointer_tokens(at[1:])
        value = pointer_value(obj, at[1:])
        parent_at = "".join("/" + escape(t) for t in tokens[:-1])
        parent = pointer_value(obj, parent_at) if tokens else value
        context = value if isinstance(value, dict) else parent
        if not isinstance(context, dict) and tokens:
            for stop in range(len(tokens) - 2, -1, -1):
                enclosing = pointer_value(obj, "".join("/" + escape(t) for t in tokens[:stop]))
                if isinstance(enclosing, dict):
                    context = enclosing
                    break
        fields = {k: v for k, v in context.items() if type(v) in (str, int, float)} if isinstance(context, dict) else {}
        return {"at": at, "selected": lexical(value), "context": lexical(context), "fields": fields}
    raise ValueError("unknown locator; use L7, L7-L10, R2C5 or J/pointer")


def source_record(root, source):
    path = relative(root, source["file"])
    if source.get("manual_source"):
        if not isinstance(source.get("at"), str) or not source["at"].strip() or not isinstance(
                source.get("quote"), str) or not source["quote"].strip():
            raise ValueError("manual_source requires precise location and nonempty transcription")
        return None
    record = location(path, source["at"])
    record["origin"] = path.as_posix()
    quote = source["quote"]
    if not isinstance(quote, str) or not quote.strip() or quote not in record["selected"]:
        raise ValueError("quote is absent from the exact location")
    return record


def exact_number(text, token):
    pattern = r"(?<![A-Za-z_\d.+\-−])" + re.escape(str(token)) + NUMBER_END
    return re.search(pattern, text) is not None


def measure_in(text, value, unit):
    if not unit:
        pattern = r"(?<![A-Za-z_\d.+\-−])" + re.escape(str(value)) + NUMBER_END + (
            r"(?![A-Za-zµμ%/·])"
            r"(?!\s*(?:ms|us|µs|μs|ns|s|min|h|mm|cm|µm|μm|m|nm|mV|V|µV|μV|Hz|kHz|MHz|%|pp)"
            r"(?=$|[\s,.;:，。)/·^²³]))")
        return re.search(pattern, text) is not None
    pattern = (r"(?<![A-Za-z_\d.+\-−])" + re.escape(str(value)) + r"\s*" +
               re.escape(unit) + r"(?![A-Za-z_\d/·*^²³-]|\s*[/·*^×])")
    return re.search(pattern, text) is not None


def verify_numbers(claim, records, errors, manual):
    text = claim["text"]
    bound = set()
    leaf_refs = set()

    def quote_of(entry):
        ref = entry.get("ref")
        if type(ref) is not int or not 1 <= ref <= len(claim["sources"]):
            raise ValueError("source reference out of range")
        leaf_refs.add(ref)
        if ref not in records:
            manual.append("source %s needs manual numeric verification" % ref)
            return None
        return claim["sources"][ref - 1]["quote"]

    def sized_source(entry):
        quote = quote_of(entry)
        value = entry["source"]
        unit = entry.get("source_unit", "")
        record = records.get(entry["ref"], {})
        if quote is not None and not measure_in(quote, value, unit):
            header_unit = unit and record.get("column", "").endswith(("(" + unit + ")", "[" + unit + "]"))
            if not (header_unit and measure_in(quote, value, "")):
                raise ValueError("source quantity absent from its quote or unit-bearing table header")
        return quantity(value, unit)

    def written(entry, unit_aware=False):
        phrase = entry.get("phrase", text)
        if not isinstance(phrase, str) or phrase not in text:
            raise ValueError("written phrase is absent from the claim")
        value = entry["written"]
        unit = entry.get("written_unit", "")
        if not (measure_in(phrase, value, unit) if unit_aware else exact_number(phrase, value)):
            raise ValueError("written number, sign or unit is absent from the claim phrase")
        bound.add(str(value))
        return value, unit

    def exact(entry):
        value, _ = written(entry)
        quote = quote_of(entry)
        source = entry["source"]
        required = entry.get("requires", [])
        required = [required] if isinstance(required, str) else required
        if decimal(value) != decimal(source):
            raise ValueError("numeric values differ")
        if quote is not None and (not exact_number(quote, source) or any(
                fragment not in quote for fragment in required)):
            raise ValueError("source number or required literal absent from quote")

    def equal_quantity(entry):
        value, unit = written(entry, True)
        if quantity(value, unit) != sized_source(entry):
            raise ValueError("quantities differ in dimension or signed value")

    def derived(entry):
        inputs = [sized_source(leaf) for leaf in entry["operands"]]
        operation = entry["op"]
        if not inputs or operation in {"ratio", "percent", "difference"} and len(inputs) != 2:
            raise ValueError("wrong derived operand count")
        dimensions, values = zip(*inputs)
        out_unit = entry.get("written_unit", "")
        result_dimension, result_scale = quantity(1, out_unit)
        with localcontext() as ctx:
            ctx.prec = 80
            if operation in {"difference", "sum", "mean"}:
                if len(set(dimensions + (result_dimension,))) != 1:
                    raise ValueError("derived dimensions do not agree")
                output = values[0] - values[1] if operation == "difference" else sum(values)
                if operation == "mean":
                    output /= len(values)
            elif operation in {"ratio", "percent"}:
                if dimensions[0] != dimensions[1] or out_unit != ("%" if operation == "percent" else ""):
                    raise ValueError("ratio requires matching dimensions and explicit output scale")
                output = None if not values[1] else values[0] / values[1]
                if output is not None and operation == "percent":
                    output *= 100
            elif operation == "product":
                nonscalar = tuple(dim for dim in dimensions if dim != "scalar")
                if nonscalar not in ((), (result_dimension,)) or not nonscalar and result_dimension != "scalar":
                    raise ValueError("product requires a supported output dimension")
                output = Decimal(1)
                for value in values:
                    output *= value
            else:
                raise ValueError("unknown derived operation")
            if output is None:
                phrase = entry.get("phrase", "")
                if entry["written"] is not None or not phrase or phrase not in text or not re.search(
                        r"(?i)undefined|未定义|无法计算", phrase):
                    raise ValueError("zero denominator: explicitly write undefined and set written to null")
                return
            value, unit = written(entry, True)
            output /= result_scale
            places = entry.get("places")
            if places is not None:
                if type(places) is not int or not 0 <= places <= 50:
                    raise ValueError("places must be an integer between 0 and 50")
                mode = {"half_even": "ROUND_HALF_EVEN", "half_up": "ROUND_HALF_UP"}.get(entry.get("rounding"))
                if mode is None:
                    raise ValueError("explicit rounding mode required with places")
                output = output.quantize(Decimal(1).scaleb(-places), rounding=mode)
            if decimal(value) != output:
                raise ValueError("derived value differs from recomputation: " + str(output))

    for field, handler in (("numbers", exact), ("quantities", equal_quantity), ("derived", derived)):
        for index, entry in enumerate(claim.get(field, []), 1):
            try:
                handler(entry)
            except LOCATIONS + (ArithmeticError,) as exc:
                errors.append("%s %d: %s" % (field, index, exc))
    for token in sorted(set(NUMBERS.findall(text)) - bound):
        manual.append("unbound numeric token: " + token)
    return leaf_refs


def scoped_passage(check, claim, ref, record, manual):
    required = [check["subject"], check["condition"]]
    if "value" in check:
        required.append(check["value"])
    if any(not isinstance(fragment, str) or not fragment for fragment in required):
        raise ValueError("subject, condition and any value must be nonempty literal fragments")
    if record is None:
        manual.append("same_passage requires checking the original native record")
        return
    def has_fragment(passage, fragment):
        left = r"(?<![A-Za-z0-9_.-])" if re.match(r"[A-Za-z0-9_]", fragment) else ""
        right = r"(?![A-Za-z0-9_.-])" if re.search(r"[A-Za-z0-9_]$", fragment) else ""
        return re.search(left + re.escape(fragment) + right, passage) is not None

    original = record["context"]
    if any(not has_fragment(original, fragment) for fragment in required):
        raise ValueError("subject, condition or value absent from the same source record")
    lines = original.splitlines() if LINE.fullmatch(record["at"]) else [original]
    candidates = [line for line in lines if all(has_fragment(line, f) for f in required)]
    if not candidates:
        manual.append("subject and condition span original lines; verify record membership")
        return
    # A text record can mention several subjects with an explicit repeated field.
    subject_key = re.match(r"([\w.-]+)\s*[:=]", check["subject"])
    if LINE.fullmatch(record["at"]):
        split = []
        for line in candidates:
            if not subject_key:
                clauses = re.split(r"[;；|]", line)
                if len(clauses) > 1:
                    manual.append("same original line has multiple clauses; verify how conditions attach")
                split.extend(clauses)
                continue
            separator = re.compile(r"(?<![\w.-])" + re.escape(subject_key[1]) + r"\s*[:=]")
            starts = [match.start() for match in separator.finditer(line)]
            if len(starts) > 1:
                manual.append("same original line names multiple subjects; confirm exact clause and meaning")
                split.extend(line[a:b] for a, b in zip(starts, starts[1:] + [len(line)]))
            else:
                split.append(line)
        candidates = split
    operands = list(claim.get("numbers", [])) + list(claim.get("quantities", []))
    for derivation in claim.get("derived", []):
        operands.extend(derivation.get("operands", []))
    values = [item for item in operands if item.get("ref") == ref]

    def contains(passage, item):
        if "source_unit" not in item:
            return exact_number(passage, item["source"])
        unit = item["source_unit"]
        header = record.get("column", "")
        return measure_in(passage, item["source"], unit) or bool(
            header.endswith(("(" + unit + ")", "[" + unit + "]"))
            and measure_in(record["selected"], item["source"], ""))

    if not any(all(has_fragment(candidate, fragment) for fragment in required) and
               all(contains(candidate, item) for item in values) for candidate in candidates):
        raise ValueError("subject, condition and bound values do not belong to the same clause")


def audit(root, ledger, draft, artifact_root=None):
    claims = ledger["claims"]
    if not isinstance(claims, list):
        raise ValueError("claims must be an array")
    results, documents, spans = [], {None: draft}, {}
    ids = Counter(claim["id"] for claim in claims)
    for claim in claims:
        text, cid = claim["text"], claim["id"]
        errors, manual, records = [], [], {}
        artifact = claim.get("artifact")
        if artifact not in documents:
            try:
                if artifact_root is None:
                    raise ValueError("claim artifact requires an output root")
                documents[artifact] = read_text(relative(artifact_root, artifact))
            except LOCATIONS as exc:
                errors.append("claim artifact: " + str(exc))
        document = documents.get(artifact, "")
        if not isinstance(cid, str) or not cid.strip() or ids[cid] != 1:
            errors.append("claim ID empty, invalid or duplicated")
        if not isinstance(text, str) or not text.strip():
            errors.append("claim text is empty or invalid")
            text = ""
        positions = [m.start() for m in re.finditer("(?=" + re.escape(text) + ")", document)] if text else []
        if len(positions) != 1:
            errors.append("claim text must occur exactly once in draft")
        else:
            spans.setdefault(artifact, []).append((positions[0], positions[0] + len(text)))
        position = positions[0] if len(positions) == 1 else None
        draft_at = None
        if position is not None:
            a = document.count("\n", 0, position) + 1
            b = document.count("\n", 0, position + len(text.rstrip("\n"))) + 1
            draft_at = "L%d-L%d" % (a, b) if a != b else "L%d" % a
        sources = claim.get("sources", [])
        if not isinstance(sources, list):
            raise ValueError("claim sources must be an array")
        if not sources:
            manual.append("claim has no locatable evidence")
        for index, source in enumerate(sources, 1):
            try:
                record = source_record(root, source)
                if record is None:
                    manual.append("source %d requires opening the original page" % index)
                else:
                    records[index] = record
            except LOCATIONS as exc:
                errors.append("source %d: %s" % (index, exc))
        for key in ("same_passage", "scope"):
            for check in claim.get(key, []):
                try:
                    ref = check["ref"]
                    if type(ref) is not int or not 1 <= ref <= len(sources):
                        raise ValueError("source reference out of range")
                    quote = sources[ref - 1]["quote"]
                    if key == "same_passage":
                        scoped_passage(check, claim, ref, records.get(ref), manual)
                    elif not check["written"] or check["written"] not in text:
                        raise ValueError("written scope absent from claim")
                    elif not check["source"] or check["source"] not in quote:
                        raise ValueError("scope absent from the original quote")
                except LOCATIONS as exc:
                    errors.append(key + ": " + str(exc))
        leaf_refs = verify_numbers(dict(claim, text=text, sources=sources), records, errors, manual)
        target = claim.get("target_ref")
        if target is not None and (type(target) is not int or not 1 <= target <= len(sources)):
            errors.append("target_ref out of range")
        else:
            if target in leaf_refs:
                errors.append("artifact registration cannot substitute for the observation")
            try:
                refs = claim.get("run_identity", {}).get("refs", [])
                if any(type(ref) is not int or not 1 <= ref <= len(sources) or ref == target for ref in refs):
                    raise ValueError("invalid observation reference")
                if target in records:
                    formal = records[target]
                    observations = set(refs) | leaf_refs if refs or leaf_refs else set(records) - {target}
                    if any((records[ref]["origin"], records[ref]["context"]) ==
                           (formal["origin"], formal["context"]) for ref in observations if ref in records):
                        errors.append("formal registry and observation use the same original record")
                conflicts, notes = attribution(dict(claim, text=text), records, leaf_refs)
                errors.extend(conflicts)
                manual.extend(notes)
            except LOCATIONS + (AttributeError,) as exc:
                errors.append(str(exc))
        anchors = [{"file": source.get("file"), "at": source.get("at"), "quote": source.get("quote"),
                    "state": "located" if i in records else "manual" if source.get("manual_source") else "unverified"}
                   for i, source in enumerate(sources, 1)]
        results.append({"id": cid, "offset": position, "artifact": artifact, "at": draft_at, "sources": anchors,
                        "evidence_count": len(records), "errors": errors, "manual": manual,
                        "status": "errors" if errors else "needs_review" if manual else "mechanical_ok"})
    unregistered = []
    for artifact, document in documents.items():
        for line in re.finditer(r"[^\n]+", document):
            pieces = list(line[0])
            for start, end in spans.get(artifact, []):
                a, b = max(start, line.start()), min(end, line.end())
                if a < b:
                    pieces[a - line.start():b - line.start()] = " " * (b - a)
            if any(mentions("".join(pieces))):
                unregistered.append({"artifact": artifact, "at": "L%d" % (document.count("\n", 0, line.start()) + 1),
                                     "text": line[0]})
    statuses = {row["status"] for row in results}
    return {"claims": results, "unregistered_attributions": unregistered,
            "status": "errors" if "errors" in statuses else "needs_review" if
            "needs_review" in statuses or unregistered else "mechanical_ok"}


def matches(path, literal, limit, key=None):
    if path.suffix.lower() == ".json" and key is not None:
        from settings import json_items

        text = read_text(path)
        result = [{"at": row["at"], "value": row["value"], "context": location(path, row["at"], text)["context"]}
                  for row in json_items(load(path), str(path)) if row["key"].lower() == key.lower()]
    elif path.suffix.lower() in TABLES and key is not None:
        from common import table

        header, data = table(path)
        column = header.index(key) + 1
        result = [{"at": "R%dC%d" % (row, column), "value": fields[key], "context": fields}
                  for row, fields in data]
    else:
        from common import assignments

        result = []
        for line_number, line in enumerate(text_lines(path), 1):
            if literal is not None and literal not in line:
                continue
            fields = assignments(line) if key is not None else {}
            if key is not None and key.lower() not in fields:
                continue
            start = max(0, line.lower().find((literal or key or "").lower()) - 100) if len(line) > 320 else 0
            excerpt = line[start:start + 320]
            obj = {"at": "L%d" % line_number, "context": excerpt}
            if len(line) > len(excerpt):
                obj.update(context_column=start + 1, context_omitted=len(line) - len(excerpt))
            if key is not None:
                obj["value"] = fields[key.lower()]
            result.append(obj)
    return {"file": str(path), "matches": result[:limit], "omitted": max(0, len(result) - limit)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    read = sub.add_parser("read")
    read.add_argument("file", type=Path)
    selector = read.add_mutually_exclusive_group()
    selector.add_argument("--at")
    selector.add_argument("--find")
    read.add_argument("--limit", type=positive, default=50)
    align = sub.add_parser("align")
    align.add_argument("files", nargs="+", type=Path)
    align.add_argument("--key", required=True)
    align.add_argument("--limit", type=positive, default=50)
    verify = sub.add_parser("audit")
    verify.add_argument("root")
    verify.add_argument("ledger")
    verify.add_argument("draft")
    verify.add_argument("--artifact-root", type=Path)
    args = parser.parse_args()
    if args.action == "read":
        if args.at:
            return {"file": str(args.file), **location(args.file, args.at)}, 0
        return matches(args.file, args.find, args.limit), 0
    if args.action == "align":
        files, errors = [], []
        for path in args.files:
            try:
                files.append(matches(path, None, args.limit, args.key))
            except LOCATIONS as exc:
                errors.append({"file": str(path), "error": str(exc)})
        return {"files": files, "errors": errors}, 3 if errors else 0
    result = audit(args.root, load(args.ledger), read_text(args.draft), args.artifact_root)
    return result, {"mechanical_ok": 0, "errors": 1, "needs_review": 3}[result["status"]]


if __name__ == "__main__":
    raise SystemExit(cli(main))
