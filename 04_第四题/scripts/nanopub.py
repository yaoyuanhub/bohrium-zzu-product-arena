"""Commands for indexing, quote discovery, compilation and contract read-back."""
import argparse
import json
from pathlib import Path
import sys
from materials import index_files, read_json, write_file, write_json
from compile_claims import compile_draft
from graphs import export_nquads


def check_contract(case, result):
    problems = []
    warnings = []
    if not isinstance(result, dict) or "case_id" not in case or result.get("case_id") != case["case_id"] or type(result.get("case_id")) is not type(case["case_id"]):
        return ["case_id mismatch or non-object result"], []
    spec = case.get("output_contract")
    if not spec:
        return [], ["No machine-readable contract; review task.md and output manually"]
    if isinstance(spec, dict) and "properties" not in spec and "$schema" not in spec and spec.get("type") != "object":
        for name in ("required_fields", "required_keys", "fields"):
            fields = spec.get(name)
            if isinstance(fields, (dict, list)):
                if isinstance(fields, list) and fields and all(isinstance(x, dict) and "name" in x for x in fields):
                    fields = {x["name"]: x.get("type") for x in fields if x.get("required", True)}
                spec = fields
                warnings.append("Read the surrounding contract for file, format and optional-field constraints")
                break
    if isinstance(spec, dict) and ("properties" in spec or "$schema" in spec or spec.get("type") == "object"):
        try:
            import jsonschema
        except ImportError:
            warnings.append("jsonschema unavailable: checked required keys only; review schema manually")
            keys = spec.get("required", [])
        else:
            cls = jsonschema.validators.validator_for(spec)
            cls.check_schema(spec)
            for error in cls(spec).iter_errors(result):
                problems.append(f"{error.json_path}: {error.message}")
            return problems, warnings
    elif isinstance(spec, list) and all(isinstance(k, str) for k in spec):
        keys = spec
    elif isinstance(spec, dict):
        keys = list(spec)
        for k, hint in spec.items():
            if k not in result or not isinstance(hint, str):
                continue
            typ = hint.split(" ", 1)[0].lower()
            types = {"array":list, "object":dict, "string":str, "boolean":bool, "integer":int, "number":(float,int)}
            if typ in types and (not isinstance(result[k], types[typ]) or typ in ("integer","number") and isinstance(result[k],bool)):
                problems.append(k + ": wrong field type")
            elif "|" in typ and " " not in hint and result[k] not in hint.split("|"):
                problems.append(k + ": expected one of " + hint)
        warnings.append("Field-map check; review any prose, nesting and task.md requirements")
    else:
        return [], ["Unrecognized contract form; inspect the original instructions manually"]
    problems.extend("missing " + k for k in keys if k not in result)
    return problems, warnings


def main():
    p = argparse.ArgumentParser(__doc__)
    cmds = p.add_subparsers(dest="cmd", required=True)
    i = cmds.add_parser("index")
    i.add_argument("--root", required=True)
    i.add_argument("--out", required=True)
    i.add_argument("files", nargs="+", help="actual paths, under --root")
    f = cmds.add_parser("find")
    f.add_argument("index")
    f.add_argument("text")
    f.add_argument("--limit", type=int, default=25)
    b = cmds.add_parser("build")
    b.add_argument("index")
    b.add_argument("draft")
    b.add_argument("--out", required=True)
    c = cmds.add_parser("check")
    c.add_argument("case")
    c.add_argument("result")
    d = cmds.add_parser("deliver", help="validate the case-specific projection and stage final files")
    d.add_argument("case")
    d.add_argument("result", help="actual contract-shaped JSON produced by the agent")
    d.add_argument("ledger", help="compiled ledger from this case")
    d.add_argument("--out", required=True)
    d.add_argument("--json-only", action="store_true", help="case explicitly restricts deliverables to one file")
    a = p.parse_args()
    if a.cmd == "index":
        data = index_files(a.files, a.root)
        write_json(a.out, data)
        print(json.dumps({"documents":len(data["documents"]), "warnings":data["warnings"]}, ensure_ascii=False))
        return 0 if data["documents"] else 2
    if a.cmd == "find":
        if not a.text.strip() or a.limit < 1:
            p.error("find needs nonempty text and positive limit")
        import re
        pattern = re.compile(re.escape(a.text), re.I)
        n = 0
        for name, doc in read_json(a.index)["documents"].items():
            for loc, block in doc["blocks"].items():
                for hit in pattern.finditer(block):
                    print(json.dumps({"file":name,"locator":loc,"start":hit.start(),
                                      "window":block[max(0,hit.start()-65):hit.end()+90]},ensure_ascii=False))
                    n += 1
                    if n >= a.limit:
                        return 0
        return 0 if n else 1
    if a.cmd == "build":
        result = compile_draft(read_json(a.draft), read_json(a.index))
        folder = Path(a.out)
        quads = export_nquads(result)
        write_file(folder/"nanopubs.nq", quads)
        write_json(folder/"ledger.json", result)
        print(json.dumps({"status":result["status"], **result["audit"]}, ensure_ascii=False))
        return 2 if result["audit"]["rejected"] else 0
    if a.cmd == "deliver":
        case, projection, ledger = read_json(a.case), read_json(a.result), read_json(a.ledger)
        errors, warnings = check_contract(case, projection)
        if ledger.get("case_id") != case.get("case_id") or type(ledger.get("case_id")) is not type(case.get("case_id")):
            errors.append("ledger is from a different case")
        if errors:
            print(json.dumps({"errors":errors,"warnings":warnings},ensure_ascii=False))
            return 2
        folder = Path(a.out)
        if not a.json_only:
            write_file(folder/"nanopubs.nq", export_nquads(ledger))
            write_json(folder/"ledger.json", ledger)
        write_json(folder/"result.json", projection)
        print(json.dumps({"result":str(folder/"result.json"),"warnings":warnings},ensure_ascii=False))
        return 0
    errors, warnings = check_contract(read_json(a.case), read_json(a.result))
    print(json.dumps({"errors":errors,"warnings":warnings},ensure_ascii=False))
    return 2 if errors else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)

