"""Check case identity and explicitly declared output fields; no external dependencies."""
import argparse
import json
from pathlib import Path
import sys


TYPES = {"object": dict, "array": list, "string": str, "number": (float, int),
         "integer": int, "boolean": bool, "null": type(None)}


def verify(data, spec, path, errors, root=None):
    if isinstance(spec, str):
        if spec in TYPES:
            verify(data, {"type": spec}, path, errors, root)
        elif spec == "relative path":
            if not isinstance(data, str) or not data.strip() or Path(data).is_absolute() or ".." in Path(data).parts:
                errors.append(path + " expects a relative artifact path")
            elif root is not None:
                target = (root / data).resolve()
                if root.resolve() not in target.parents or not target.is_file():
                    errors.append(path + " artifact missing or outside the output directory")
        return
    if not isinstance(spec, dict):
        return
    typ = spec.get("type")
    if isinstance(typ, str) and typ in TYPES:
        if not isinstance(data, TYPES[typ]) or (typ in ("number", "integer") and isinstance(data, bool)):
            errors.append(path + " expects " + typ)
            return
    if isinstance(data, list) and "items" in spec:
        for index, item in enumerate(data):
            verify(item, spec["items"], f"{path}[{index}]", errors, root)
    if not isinstance(data, dict):
        return
    props = spec.get("properties", {})
    required = spec.get("required", [])
    if isinstance(required, list):
        for key in required:
            if isinstance(key, str) and key not in data:
                errors.append(path + " missing " + key)
    if isinstance(props, dict):
        for key, sub in props.items():
            if key in data:
                verify(data[key], sub, f"{path}.{key}", errors, root)


def check(case, result, root=None):
    errors = []
    if not isinstance(result, dict) or "case_id" not in case or result.get("case_id") != case["case_id"]:
        return ["wrong or missing case_id"]
    spec = case.get("output_contract")
    if isinstance(spec, list) and all(isinstance(x, str) for x in spec):
        verify(result, {"required": spec}, "$", errors, root)
    elif isinstance(spec, dict):
        if spec.get("type") == "object" or isinstance(spec.get("properties"), dict) or isinstance(spec.get("required"), list):
            verify(result, spec, "$", errors, root)
        elif "required_fields" in spec or "fields" in spec:
            fields = spec.get("required_fields", spec.get("fields"))
            if isinstance(fields, list):
                names = [f if isinstance(f, str) else f.get("name") if isinstance(f, dict) else None for f in fields]
                if not all(isinstance(name, str) for name in names):
                    errors.append("inspect nonstandard field descriptors manually")
                else:
                    props = {f["name"]: f for f in fields if isinstance(f, dict)}
                    verify(result, {"required": names, "properties": props}, "$", errors, root)
            elif isinstance(fields, dict):
                verify(result, {"required": list(fields), "properties": fields}, "$", errors, root)
            else:
                errors.append("inspect nonstandard fields manually")
        else:
            verify(result, {"required": list(spec), "properties": spec}, "$", errors, root)
    else:
        errors.append("no machine-readable output contract; inspect the case manually")
    return errors


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case", type=Path)
    cli.add_argument("result", type=Path)
    args = cli.parse_args()
    try:
        case, result = (json.loads(p.read_text(encoding="utf-8-sig")) for p in (args.case, args.result))
        issues = check(case, result, args.result.parent)
    except (ValueError, TypeError, OSError) as err:
        sys.exit(str(err))
    if issues:
        sys.exit("\n".join(issues))
    print("Case ID and recognized contract checks passed. Review paths, content and any additional constraints.")
