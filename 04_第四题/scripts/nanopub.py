"""Direct index, find, compile, projection, validation and export commands."""
import argparse
from pathlib import Path
import sys

from common import atomic, encode, load, save, under
from contract import consistency, contract, project, shape
from evidence import occurrences
from ledger import compile_batches
from materials import catalog, extract, index_tree
from numeric import rates
from study import add_ocr_flags, new_artifacts
from ocr import options as ocr_options, validate as validate_ocr
from tables import tabulate_document


def contains_record(rebuilt, stored):
    if isinstance(stored,dict):
        return isinstance(rebuilt,dict) and all(key in rebuilt and contains_record(rebuilt[key],value)
                                                for key,value in stored.items())
    if isinstance(stored,list):
        return isinstance(rebuilt,(list,tuple)) and len(rebuilt)==len(stored) and all(
            contains_record(a,b) for a,b in zip(rebuilt,stored))
    return rebuilt==stored


def run(args):
    if args.command == "index":
        base = Path(args.input).resolve()
        case = load(under(base, "case.json"))
        settings = ocr_options(args)
        validate_ocr(settings)
        index = index_tree(base, case, args.file, ocr_settings=settings,cache=args.output.parent / "ocr")
        save(args.output, index)
        return {"files": len(index["documents"]), "warnings": index["warnings"]}
    if args.command == "find":
        index = load(args.index)
        if not args.quote:
            raise ValueError("Quote cannot be empty")
        return [{"file": name, "locator": loc, "start": p, "end": p + len(args.quote)}
                for name, doc in index["documents"].items() if not args.file or name == args.file
                for loc, block in doc["blocks"].items()
                for p in occurrences(block["text"], args.quote)]
    if args.command == "rates":
        path = args.table.resolve()
        data = rates(extract(path, path.name), load(args.selector))
        if args.output:
            save(args.output, data)
        return data
    if args.command == "vocabulary":
        return load(Path(__file__).resolve().parents[1] / "relations.json")
    if args.command == "build":
        case, index, draft = load(args.case), load(args.index), load(args.draft)
        root = args.case.resolve().parent
        for name, expected in index["documents"].items():
            has_layout = "layout_warning" in expected or any(
                key.startswith("pdf-block:") for key in expected["blocks"])
            actual = extract(under(root, name), name, expected["view"], with_layout=has_layout or "pages" in expected,
                             objects="pages" in expected,ocr_settings=expected.get("ocr_settings"))
            if "tables" in expected and "tables" not in actual:
                actual["tables"] = tabulate_document(actual)
            if "pages" not in expected and has_layout:
                # Legacy geometry used a narrower caption classifier. Validate its text and
                # coordinates while leaving the stored classification for legacy drafts.
                expected = {**expected,"blocks":{
                    loc:{key:value for key,value in block.items() if
                         not (loc.startswith("pdf-block:") and key in {"kind","flags"})}
                    for loc,block in expected["blocks"].items()}}
            if not contains_record(actual,expected):
                raise ValueError(f"Index differs from original material: {name}")
        state = load(args.state) if args.state else {"case_id": case["case_id"], "status": "partial"}
        ledger, quality = compile_batches(index, catalog(index, case), case, state, [(args.draft.name, draft)])
        save(args.output, ledger)
        if args.quality:
            save(args.quality, quality)
        return quality
    spec = contract(load(args.case), args.exact_fields)
    ledger = load(args.ledger)
    if args.command == "check":
        result = load(args.result)
    elif args.command == "project":
        result = project(ledger, spec, fields=load(args.fields) if args.fields else None)
    else:
        result = load(args.result) if args.result else project(
            ledger, spec, fields=load(args.fields) if args.fields else None)
    errors, mode = shape(result, spec)
    errors += consistency(result, ledger)
    if not errors:
        if args.command == "project":
            save(args.output, result)
        elif args.command == "deliver":
            result_path, artifacts, checks = new_artifacts(ledger, spec, args.out.resolve(),
                                                          args.rdf, args.claims_export,args.export_all,
                                                          load(args.quality) if args.quality else None)
            for path, content in artifacts.items():
                atomic(path, content)
            save(result_path, result)
            return {"errors": [], "validation": mode, "artifacts": checks}
    return {"errors": errors, "validation": mode}


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    cli = commands.add_parser("index")
    cli.add_argument("--input", required=True)
    cli.add_argument("--file", action="append")
    cli.add_argument("--output", required=True, type=Path)
    add_ocr_flags(cli)
    cli = commands.add_parser("find")
    cli.add_argument("--index", required=True, type=Path)
    cli.add_argument("--file")
    cli.add_argument("--quote", required=True)
    cli = commands.add_parser("rates")
    cli.add_argument("--table", required=True, type=Path)
    cli.add_argument("--selector", required=True, type=Path)
    cli.add_argument("--output", type=Path)
    commands.add_parser("vocabulary")
    cli = commands.add_parser("build")
    for name in ("case", "index", "draft", "output"):
        cli.add_argument("--" + name, required=True, type=Path)
    cli.add_argument("--state", type=Path)
    cli.add_argument("--quality", type=Path)
    for name in ("project", "check", "deliver"):
        cli = commands.add_parser(name)
        cli.add_argument("--case", required=True, type=Path)
        cli.add_argument("--ledger", required=True, type=Path)
        cli.add_argument("--exact-fields", action="store_true")
        if name == "project":
            cli.add_argument("--fields", type=Path)
            cli.add_argument("--output", required=True, type=Path)
        elif name == "check":
            cli.add_argument("--result", required=True, type=Path)
        else:
            given = cli.add_mutually_exclusive_group()
            given.add_argument("--fields", type=Path)
            given.add_argument("--result", type=Path)
            cli.add_argument("--out", required=True, type=Path)
            cli.add_argument("--rdf", choices=("nq", "trig", "jsonld"))
            cli.add_argument("--claims-export", choices=("csv", "jsonl"))
            cli.add_argument("--export-all",action="store_true")
            cli.add_argument("--quality",type=Path)
    try:
        output = run(parser.parse_args())
        print(encode(output))
        return 2 if isinstance(output, dict) and output.get("errors") else 0
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(encode({"error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
