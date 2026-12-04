"""Validate a compatibility result or assemble it from existing output artifacts."""
import argparse
import json
from pathlib import Path

from compat_contract import extra_fields, validate
from contract import apply_bindings, check_files, read, write


def deliver(case_path, result, fields, json_bindings, text_bindings, file_bindings):
    case = read(case_path)
    data = dict(extra_fields(fields, case))
    data["case_id"] = case["case_id"]
    edits = []
    for mode, group in (("json", json_bindings), ("text", text_bindings), ("path", file_bindings)):
        for field, path, *source in group:
            pointer = field if field.startswith("/") else "/" + field.replace("~", "~0").replace("/", "~1")
            bound = (result.parent / path).resolve()
            if bound == result.resolve():
                raise ValueError("artifact cannot reference the result itself")
            item = {"mode": mode, "field": pointer, "file": path}
            if source:
                item["source_pointer"] = source[0]
            edits.append(item)
    apply_bindings(data, edits, result.parent)
    errors = validate(case, data)
    if errors:
        raise ValueError("\n".join(errors))
    spec = case.get("output_contract")
    if isinstance(spec, dict) and ("properties" in spec or "$schema" in spec):
        check_files(spec, data, result.parent)
    write(result, data)
    return result


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    operations = cli.add_subparsers(dest="op", required=True)
    for name in ("check", "deliver"):
        child = operations.add_parser(name)
        child.add_argument("--case", type=Path, default=Path("/input/case.json"))
        child.add_argument("--result", type=Path, default=Path("/app/output/result.json"))
    child = operations.choices["deliver"]
    child.add_argument("--fields", type=Path)
    child.add_argument("--json", nargs=3, action="append", default=[], metavar=("DEST", "FILE", "POINTER"))
    child.add_argument("--text", nargs=2, action="append", default=[], metavar=("DEST", "FILE"))
    child.add_argument("--file", nargs=2, action="append", default=[], metavar=("DEST", "FILE"))
    args = cli.parse_args()
    try:
        if args.op == "check":
            errors = validate(read(args.case), read(args.result))
            print(json.dumps({"contract_errors": errors}, ensure_ascii=False))
            return int(bool(errors))
        print(deliver(args.case, args.result, args.fields, args.json, args.text, args.file))
    except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
        cli.exit(1, str(error) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
