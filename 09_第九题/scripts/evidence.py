"""Read located source records and audit selected claims against the actual draft."""
import argparse
import csv
import json
import re
import sys
from decimal import Decimal, InvalidOperation, localcontext
from pathlib import Path

sys.dont_write_bytecode = True
from run_identity import LocatedRecords, assess, identity_spans

NUMBER = re.compile(r"(?<![0-9.])[+−-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+−-]?\d+)?(?!\d|\.\d)")
OPS = {"sum", "difference", "ratio", "mean", "product", "percent"}


def decode(path):
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    if b"\x00" in raw:
        raise ValueError(f"binary file needs its native reader: {path.name}")
    return raw.decode("utf-8-sig")


def leaves(node, pointer=""):
    if isinstance(node, dict):
        for key, value in node.items():
            escaped = key.replace("~", "~0").replace("/", "~1")
            yield from leaves(value, pointer + "/" + escaped)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from leaves(value, pointer + "/" + str(index))
    else:
        value = node if isinstance(node, str) else json.dumps(node, ensure_ascii=False)
        yield "J" + pointer, value


def records(path):
    content = decode(path)
    for i, line in enumerate(content.splitlines(), 1):
        yield f"L{i}", line
    ext = path.suffix.lower()
    if ext == ".json":
        yield from leaves(json.loads(content))
    if ext in {".csv", ".tsv"}:
        import io
        reader = csv.reader(io.StringIO(content, newline=""), delimiter="," if ext == ".csv" else "\t")
        for row, cells in enumerate(reader, 1):
            for col, value in enumerate(cells, 1):
                yield f"R{row}C{col}", value


def print_records(args):
    terms = [s.casefold() for s in args.find]
    found = 0
    for loc, value in records(args.file):
        if args.at and args.at != loc:
            continue
        if terms and not any(s in (loc + " " + value).casefold() for s in terms):
            continue
        if found >= args.limit:
            print("more matches available; narrow --find or use --at", file=sys.stderr)
            break
        print(json.dumps({"at": loc, "value": value}, ensure_ascii=False))
        found += 1
    if found == 0:
        raise ValueError("no matching record")


def candidates(path, keys):
    """Return explicitly labelled values. The surrounding record preserves run context."""
    aliases = {key.casefold().replace("-", "_") for key in keys}
    if path.suffix.lower() == ".json":
        for loc, value in leaves(json.loads(decode(path))):
            key = loc.rsplit("/", 1)[-1].replace("~1", "/").replace("~0", "~")
            if key.casefold().replace("-", "_") in aliases:
                yield loc, key, value, loc
        return
    if path.suffix.lower() in {".csv", ".tsv"}:
        import io
        sep = "," if path.suffix.lower() == ".csv" else "\t"
        rows = csv.reader(io.StringIO(decode(path), newline=""), delimiter=sep)
        header = next(rows, [])
        columns = [i for i, h in enumerate(header) if h.strip().casefold().replace("-", "_") in aliases]
        for r, row in enumerate(rows, 2):
            for i in columns:
                if i < len(row):
                    yield f"R{r}C{i+1}", header[i], row[i], dict(zip(header, row))
        return
    # Explicitly named scalars in assignments, dictionary-like configs and CLI flags.
    alternatives = "|".join("[-_]".join(re.escape(part) for part in re.split("[-_]", key))
                            for key in keys)
    pattern = re.compile(r"(?<![\w.-])(?:(?:--(?P<flag>" + alternatives +
                         r")(?:=|\s+))|(?P<key>" + alternatives + r")\s*[:=]\s*)"
                         r"(?P<v>\"[^\"\n]*\"|'[^'\n]*'|[^\s,;#\]\}]+)", re.I)
    section = ""
    for i, line in enumerate(decode(path).splitlines(), 1):
        clean = line.strip()
        if not clean or clean.startswith(("#", ";", "//")):
            continue
        if re.fullmatch(r"\[[^\]]+\]", clean):
            section = clean
        for match in pattern.finditer(line):
            yield f"L{i}", match["flag"] or match["key"], match["v"], (section + " " + line).strip()


def align(args):
    require(args.limit > 0 and all(k.strip() for k in args.key), "empty key or bad limit")
    matches, skipped, issues = [], 0, []
    for path in args.files:
        try:
            for loc, key, value, context in candidates(path, args.key):
                if len(matches) >= args.limit:
                    skipped += 1
                    continue
                matches.append({"file": str(path), "at": loc, "key": key,
                                "value": value, "context": context})
        except (OSError, ValueError, csv.Error) as exc:
            issues.append({"file": str(path), "error": str(exc)})
    values = sorted({m["value"] for m in matches})
    print(json.dumps({"matches": matches, "distinct_shown": values, "omitted": skipped,
                      "read_errors": issues}, ensure_ascii=False, indent=2))
    return 1 if issues or not matches else 0


def require(ok, message):
    if not ok:
        raise ValueError(message)


def nonempty(record, key):
    val = record[key]
    require(isinstance(val, str) and val.strip(), f"{key} needs nonempty text")
    return val


def source_row(root, source, cache):
    rel = Path(nonempty(source, "file"))
    require(not rel.is_absolute(), "use a relative source file")
    path = (root / rel).resolve()
    require(root in path.parents, "source outside evidence root")
    if path not in cache:
        cache[path] = dict(records(path))
    loc = nonempty(source, "at")
    require(loc in cache[path], f"{rel} {loc}: location missing")
    quote = nonempty(source, "quote")
    require(quote in cache[path][loc], f"{rel} {loc}: quotation mismatch")
    return quote


def literal_number(raw, text):
    require(isinstance(raw, str) and NUMBER.fullmatch(raw), "number must be a quoted decimal literal")
    normalized = raw.replace("−", "-")
    require(any(m.group().replace("−", "-") == normalized for m in NUMBER.finditer(text)),
            f"numeric token {raw!r} absent")
    return Decimal(normalized)


# Multipliers are powers of ten relative to each listed base unit.
# Offset units, compound units, counts and percentages need a human interpretation.
UNIT_SCALES = {
    "time": {"s": 0, "ms": -3, "µs": -6, "μs": -6, "us": -6, "ns": -9},
    "length": {"m": 0, "cm": -2, "mm": -3, "µm": -6, "μm": -6, "um": -6, "nm": -9},
    "frequency": {"Hz": 0, "kHz": 3, "MHz": 6, "GHz": 9},
    "voltage": {"V": 0, "mV": -3, "µV": -6, "μV": -6, "uV": -6},
}


def physical_quantity(raw, unit, passage):
    value = literal_number(raw, passage)
    require(isinstance(unit, str) and unit, "unit needs an explicit symbol")
    token = (r"(?<![\d.eE+-])" + re.escape(raw.replace("−", "-"))
             + r"[ \t\u00a0\u202f]*" + re.escape(unit)
             + r"(?![a-zA-Z\dµμ²³⁰¹⁴-⁹⁻⁺%]|[ \t]*(?:[/·⋅×*^]|per\b|[-+]\d)"
             + r"|\s+[A-Za-zµμ]+(?:[-+]\d|\^|[⁻⁺²³⁰¹⁴-⁹]))")
    require(re.search(token, passage.replace("−", "-")) is not None,
            f"quantity {raw} {unit} absent or non-scalar")
    for dimension, scales in UNIT_SCALES.items():
        if unit in scales:
            sign, digits, exponent = value.as_tuple()
            normalized = Decimal((sign, digits, exponent + scales[unit]))
            return dimension, normalized
    raise ValueError(f"unsupported unit {unit!r}; verify its definition manually")


def compute(op, values):
    if op in {"difference", "ratio", "percent"}:
        require(len(values) == 2, f"{op} takes two operands")
        a, b = values
        if op == "difference":
            return a - b
        require(b != 0, "zero denominator")
        return (a / b) * (100 if op == "percent" else 1)
    if op in {"sum", "mean"}:
        return sum(values) / (len(values) if op == "mean" else 1)
    if op == "product":
        result = Decimal(1)
        for v in values:
            result *= v
        return result
    raise ValueError("unknown calculation")


def check_claim(claim, root, draft, cache, contexts):
    passage = nonempty(claim, "text")
    require(draft.count(passage) == 1, "passage must occur exactly once in draft")
    sources = claim["sources"]
    require(isinstance(sources, list) and sources, "no sources")
    quotes = [source_row(root, item, cache) for item in sources]
    data_refs = set()

    def quoted(binding, measurement=True):
        n = binding["ref"]
        require(type(n) is int and 1 <= n <= len(quotes), "source ref is 1-based")
        if measurement:
            data_refs.add(n - 1)
        quote = quotes[n - 1]
        for cue in binding.get("requires", []):
            require(isinstance(cue, str) and cue and cue in quote, f"source context missing: {cue!r}")
            if re.fullmatch(r"(?:run|run_id|group|phase|stage|role)=[\w./-]+", cue, re.I):
                pattern = r"(?<![\w.-])" + re.escape(cue) + r"(?![\w./-])"
                require(re.search(pattern, quote) is not None, f"inexact source identity: {cue!r}")
        return quote

    def evaluate(expr):
        if "op" not in expr:
            return literal_number(expr["source"], quoted(expr))
        require(expr["op"] in OPS, "unsupported operation")
        operands = [evaluate(a) for a in expr["operands"]]
        require(operands, "missing operands")
        return compute(expr["op"], operands)

    for binding in claim.get("scope", []):
        require(nonempty(binding, "written") in passage, "draft scope absent")
        require(nonempty(binding, "source") in quoted(binding, measurement=False), "source scope absent")
    for binding in claim.get("numbers", []):
        phrase = binding.get("phrase", passage)
        require(isinstance(phrase, str) and phrase and phrase in passage, "numeric phrase missing in draft")
        number = literal_number(binding["written"], phrase)
        source_value = literal_number(binding["source"], quoted(binding))
        require(number == source_value, "value differs; give an explicit derivation")
    for binding in claim.get("quantities", []):
        phrase = binding.get("phrase", passage)
        require(isinstance(phrase, str) and phrase and phrase in passage, "quantity phrase missing in draft")
        written = physical_quantity(binding["written"], binding["written_unit"], phrase)
        original = physical_quantity(binding["source"], binding["source_unit"], quoted(binding))
        require(written[0] == original[0], "quantity dimensions differ")
        require(written[1] == original[1], "normalized quantities differ")
    for binding in claim.get("derived", []):
        expected = literal_number(binding["written"], passage)
        with localcontext() as ctx:
            ctx.prec = 48
            result = evaluate(binding)
            if "places" in binding:
                places = binding["places"]
                require(type(places) is int and 0 <= places <= 18, "invalid decimal places")
                result = result.quantize(Decimal(1).scaleb(-places))
        require(result == expected, f"derived value: manuscript {expected}, computed {result}")

    target_ref = None
    if "target_ref" in claim:
        n = claim["target_ref"]
        require(type(n) is int and 1 <= n <= len(sources), "target_ref must index a real source, starting at 1")
        target_ref = n - 1
    if not data_refs:
        data_refs = set(range(len(sources))) - {target_ref}
    if not data_refs:
        return [], ["only the target was cited; supply the observation it identifies"]
    records_for_claim = {}
    for ref in data_refs | ({target_ref} if target_ref is not None else set()):
        item = sources[ref]
        raw = cache[(root / item["file"]).resolve()][item["at"]]
        records_for_claim[ref] = contexts.fields(item, raw)
    return assess(passage, records_for_claim, data_refs, contexts, target_ref)


def audit(args):
    root = args.root.resolve()
    require(root.is_dir(), "missing evidence directory")
    claims = json.loads(decode(args.ledger))["claims"]
    require(isinstance(claims, list) and claims, "empty claims ledger")
    draft = decode(args.draft)
    cache, ids, errors, mapped = {}, set(), [], set()
    pending, covered = [], []
    passed = 0
    contexts = LocatedRecords(root, decode)
    for i, claim in enumerate(claims, 1):
        label = f"row {i}"
        try:
            label = nonempty(claim, "id")
            require(label not in ids, "duplicate id")
            ids.add(label)
            conflicts, unresolved = check_claim(claim, root, draft, cache, contexts)
            start = draft.index(claim["text"])
            covered.append((start, start + len(claim["text"])))
            if conflicts:
                errors.append({"claim": label, "error": " | ".join(conflicts)})
            if unresolved:
                pending.append({"claim": label, "reasons": unresolved})
            if conflicts or unresolved:
                continue
            passed += 1
            for key in ("numbers", "quantities", "derived"):
                for binding in claim.get(key, []):
                    phrase = binding.get("phrase", claim["text"]) if key != "derived" else claim["text"]
                    base = start + claim["text"].index(phrase)
                    for match in NUMBER.finditer(phrase):
                        if match.group().replace("−", "-") == binding["written"].replace("−", "-"):
                            mapped.add((base + match.start(), base + match.end()))
        except (KeyError, IndexError, OSError, ValueError, TypeError, ArithmeticError, csv.Error) as exc:
            errors.append({"claim": label, "error": str(exc)})
    review = [{"line": draft.count("\n", 0, m.start()) + 1, "literal": m.group()}
              for m in NUMBER.finditer(draft) if m.span() not in mapped]
    for start, end in identity_spans(draft):
        if not any(a <= start and end <= b for a, b in covered):
            pending.append({"line": draft.count("\n", 0, start) + 1, "text": draft[start:end],
                            "reasons": ["draft identity outside a verified ledger passage"]})
    status = "conflict_or_error" if errors else ("needs_review" if pending else "checked")
    print(json.dumps({"status": status, "checked": len(claims), "passed": passed,
                      "errors": errors, "needs_review": pending, "unbound_tokens_count": len(review),
                      "review_first_40": review[:40]}, ensure_ascii=False, indent=2))
    return 1 if errors else (3 if pending else 0)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    commands = ap.add_subparsers(dest="command", required=True)
    read = commands.add_parser("read", help="show line, JSON pointer, or CSV cell records")
    read.add_argument("file", type=Path)
    read.add_argument("--find", action="append", default=[])
    read.add_argument("--at")
    read.add_argument("--limit", type=int, default=60)
    compare = commands.add_parser("align", help="locate named parameter candidates across materials")
    compare.add_argument("files", nargs="+", type=Path)
    compare.add_argument("--key", action="append", required=True)
    compare.add_argument("--limit", type=int, default=40)
    check = commands.add_parser("audit", help="verify selected evidence mappings")
    for key in ("root", "ledger", "draft"):
        check.add_argument(key, type=Path)
    args = ap.parse_args()
    try:
        if args.command == "audit":
            return audit(args)
        if args.command == "align":
            return align(args)
        require(args.limit > 0, "--limit must be positive")
        print_records(args)
        return 0
    except (OSError, ValueError, KeyError, TypeError, csv.Error, InvalidOperation) as exc:
        print(f"evidence: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
