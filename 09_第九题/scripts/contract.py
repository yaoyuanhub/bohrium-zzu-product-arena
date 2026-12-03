"""Inspect a case's output contract and check explicit, mechanical constraints.

Python 3.8+, standard library. No output files are created or modified.
Exit 1 for mechanical errors, 0 otherwise. Always read 'manual' before delivery.
"""

import argparse
import json
import operator
import re
import sys
from pathlib import Path, PureWindowsPath


KINDS = {"object", "array", "string", "integer", "number", "boolean", "null"}
ARTIFACT_FORMAT = "relative-artifact-path"
TEMPLATE_PATHS = {"relative artifact path", "relative editable artifact path",
                  "relative output artifact path"}
ANNOTATIONS = {"title", "description", "examples", "default", "$comment"}
SCHEMA_KEYS = {"type", "required", "properties", "items", "additionalProperties",
               "enum", "const", "format", "minLength", "maxLength", "minItems", "maxItems"}


def load_json(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate JSON key: " + key)
            obj[key] = value
        return obj

    def invalid(value):
        raise ValueError("invalid JSON number: " + value)

    with path.open(encoding="utf-8-sig") as handle:
        return json.load(handle, object_pairs_hook=unique, parse_constant=invalid)


def child(pointer, token):
    return pointer + "/" + str(token).replace("~", "~0").replace("/", "~1")


def pointer_value(root, pointer):
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        raise ValueError("expected JSON Pointer such as /manuscript or /artifacts/0")
    for token in pointer[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(root, list) and re.fullmatch(r"0|[1-9][0-9]*", key):
            root = root[int(key)]
        elif isinstance(root, dict):
            root = root[key]
        else:
            raise ValueError("pointer does not select a result field")
    return root


def show(value):
    return json.dumps(value, ensure_ascii=False)


def is_type(value, kind):
    if kind == "integer":
        return type(value) is int or (type(value) is float and value.is_integer())
    if kind == "number":
        return type(value) in (int, float)
    return type(value) is {"object": dict, "array": list, "string": str,
                           "boolean": bool, "null": type(None)}[kind]


def same(a, b):
    # JSON equates 1 with 1.0, but distinguishes false from 0 even inside arrays.
    if type(a) in (int, float) and type(b) in (int, float):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b


def field_names(value):
    return isinstance(value, list) and all(isinstance(x, str) and x for x in value)


def template(value):
    if isinstance(value, dict):
        return {"type": "object", "required": list(value),
                "properties": {k: template(v) for k, v in value.items()}}
    if isinstance(value, list) and len(value) == 1:
        return {"type": "array", "items": template(value[0])}
    if value == []:
        return {"type": "array"}
    if isinstance(value, str):
        spec = value.strip()
        if spec in KINDS:
            return {"type": spec}
        if spec in TEMPLATE_PATHS:
            return {"type": "string", "format": ARTIFACT_FORMAT}
        if spec == "array of records":
            return {"type": "array", "items": {"type": "object"}}
        if re.fullmatch(r"[\w-]+(?:\s*\|\s*[\w-]+)+", spec):
            values = [v.strip() for v in spec.split("|")]
            if all(v in KINDS for v in values):
                return {"type": values}
            return {"enum": values}
    return {"description": show(value)}


def normalize(contract, manual):
    """Disambiguate the supported local conventions. Never impose a default status."""
    if isinstance(contract, bool):
        return contract, []
    # A bare list may be natural-language instructions. Only unambiguous
    # identifier lists are treated as field lists without a required_fields key.
    if field_names(contract) and all(re.fullmatch(r"[\w.-]+", k) for k in contract):
        return {"type": "object", "required": contract}, []
    if not isinstance(contract, dict) or not contract:
        manual.append("核读 task.md 与原始 output_contract（缺省或未结构化）: " + show(contract))
        return {}, []
    if "required_fields" in contract:
        names = contract["required_fields"]
        if not field_names(names):
            manual.append("人工解释 required_fields: " + show(contract))
            return {}, []
        props = {k: template(contract[k]) for k in names if k in contract}
        for k, value in contract.items():
            if k not in names and k != "required_fields":
                manual.append(k + ": " + show(value))
        return {"type": "object", "required": names, "properties": props}, []
    if "schema" in contract and "case_id" not in contract:
        manual.extend(k + ": " + show(v) for k, v in contract.items() if k != "schema")
        return normalize(contract["schema"], manual)
    if ("required" in contract or isinstance(contract.get("properties"), dict)
            or "type" in contract or any(k.startswith("$") for k in contract)
            or set(contract) & {"allOf", "anyOf", "oneOf", "not", "if", "const", "enum"}):
        return contract, []
    if isinstance(contract.get("filename"), str) and "case_id" not in contract:
        manual.extend(k + ": " + show(v) for k, v in contract.items() if k != "filename")
        return {"type": "object"}, [contract["filename"]]
    # Templates describe output field names. For unrecognised prose-only maps,
    # do not invent output fields from instruction headings.
    if "case_id" in contract or any(isinstance(v, str) and
                                     (v.strip() in KINDS or v.strip() in TEMPLATE_PATHS)
                                     for v in contract.values()):
        return template(contract), []
    manual.append("人工判读字段及自然语言要求: " + show(contract))
    return {}, []


def describe(rule, pointer, manual):
    """Locate unsupported keywords even when inspecting with no result available."""
    place = pointer or "(root)"
    if isinstance(rule, bool):
        return
    if not isinstance(rule, dict):
        manual.append(place + " schema: " + show(rule))
        return
    for key, val in rule.items():
        if key in {"description", "$comment"} or key not in (SCHEMA_KEYS | ANNOTATIONS):
            manual.append(place + " " + key + ": " + show(val))
        elif key == "format" and val != ARTIFACT_FORMAT:
            manual.append(place + " format: " + show(val))
        elif key == "type":
            kinds = val if isinstance(val, list) else [val]
            if not kinds or any(not isinstance(k, str) or k not in KINDS for k in kinds):
                manual.append(place + " type: " + show(val))
        elif key == "required" and not field_names(val):
            manual.append(place + " required: " + show(val))
        elif key == "properties":
            if isinstance(val, dict):
                for name, sub in val.items():
                    describe(sub, child(pointer, name), manual)
            else:
                manual.append(place + " properties: " + show(val))
        elif key in {"items", "additionalProperties"}:
            describe(val, child(pointer, "*"), manual)
        elif key == "enum" and not isinstance(val, list):
            manual.append(place + " enum: " + show(val))
        elif key in {"minItems", "maxItems", "minLength", "maxLength"} and (
                type(val) is not int or val < 0):
            manual.append(place + " " + key + ": " + show(val))


def check_artifact(value, root):
    if not isinstance(value, str) or not value.strip():
        raise ValueError("expected a nonempty output-relative file path")
    portable = PureWindowsPath(value)
    if portable.anchor or ".." in portable.parts or ":" in value or "\x00" in value:
        raise ValueError("expected a contained relative path: " + value)
    path = (root / value).resolve(strict=True)
    path.relative_to(root)
    if not path.is_file():
        raise ValueError("not a regular file: " + value)
    with path.open("rb") as handle:
        if not handle.read(1):
            raise ValueError("empty artifact: " + value)


def verify(rule, value, pointer, errors, artifact):
    place = pointer or "(root)"
    if rule is False:
        errors.append(place + ": value forbidden by schema")
    if not isinstance(rule, dict):
        return
    kinds = rule.get("type", [])
    if not isinstance(kinds, list):
        kinds = [kinds]
    if kinds and all(isinstance(k, str) and k in KINDS for k in kinds):
        if not any(is_type(value, k) for k in kinds):
            errors.append(place + ": expected type " + show(kinds))
            return
    if isinstance(rule.get("enum"), list) and not any(same(value, v) for v in rule["enum"]):
        errors.append(place + ": outside enum " + show(rule["enum"]))
    if "const" in rule and not same(value, rule["const"]):
        errors.append(place + ": differs from const")
    if isinstance(value, dict):
        required = rule.get("required", [])
        if field_names(required):
            errors.extend(child(pointer, k) + ": required" for k in required if k not in value)
        props = rule.get("properties", {})
        if isinstance(props, dict):
            # Unknown pattern rules can explicitly allow a key. Defer additional
            # property judgments in that case instead of rejecting a valid result.
            extra = True if "patternProperties" in rule else rule.get("additionalProperties", True)
            for k, v in value.items():
                verify(props.get(k, extra), v, child(pointer, k), errors, artifact)
    if isinstance(value, list) and "items" in rule and "prefixItems" not in rule:
        for i, v in enumerate(value):
            verify(rule["items"], v, child(pointer, i), errors, artifact)
    if isinstance(value, (list, str)):
        suffix = "Items" if isinstance(value, list) else "Length"
        for prefix, compare in (("min", operator.lt), ("max", operator.gt)):
            bound = rule.get(prefix + suffix)
            if type(bound) is int and bound >= 0 and compare(len(value), bound):
                errors.append(place + ": violates " + prefix + suffix + "=" + str(bound))
    if rule.get("format") == ARTIFACT_FORMAT and isinstance(value, str):
        artifact(place, value)


def run(args):
    case = load_json(args.case)
    if not isinstance(case, dict):
        raise ValueError("case input must be an object")
    manual, errors = [], []
    case_id = case.get("case_id", case.get("id"))
    if "case_id" not in case:
        manual.append("原输入仅给 id 或无标识，核对原标识与 task.md。")
    if case_id is None:
        errors.append("missing input identifier")
    rule, files = normalize(case.get("output_contract"), manual)
    describe(rule, "", manual)
    report = {"case_id": case_id, "errors": errors, "manual": manual,
              "scope": "核对 task.md、科学事实、可编辑性、版面及实际预览须回看产物。"}
    if args.command == "inspect":
        report.update(status="errors" if errors else "inspected", rules=rule, output_files=files)
        return report

    result = load_json(args.result)
    if not isinstance(result, dict):
        raise ValueError("result must be an object")
    if "case_id" not in result or not same(case_id, result["case_id"]):
        errors.append("/case_id: missing or differs from input identifier")
    root = args.output_root.resolve(strict=True)
    if not root.is_dir():
        raise ValueError("output root is not a directory")

    def artifact(place, value):
        try:
            check_artifact(value, root)
        except (ValueError, OSError, RuntimeError) as exc:
            errors.append(place + ": " + str(exc))

    verify(rule, result, "", errors, artifact)
    for filename in files:
        artifact("filename", filename)
    for pointer in args.artifact:
        try:
            selected = pointer_value(result, pointer)
        except (ValueError, KeyError, IndexError) as exc:
            errors.append(pointer + ": " + str(exc))
            continue
        if isinstance(selected, list):
            for i, name in enumerate(selected):
                artifact(child(pointer, i), name)
        else:
            artifact(pointer, selected)
    report["status"] = "errors" if errors else ("needs_review" if manual else "mechanical_ok")
    return report


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect = commands.add_parser("inspect", help="list mechanical rules and manual requirements")
    inspect.add_argument("case", type=Path)
    check = commands.add_parser("check", help="check a result, never modify its status or files")
    check.add_argument("case", type=Path)
    check.add_argument("result", type=Path)
    check.add_argument("--output-root", required=True, type=Path)
    check.add_argument("--artifact", action="append", default=[], metavar="POINTER",
                       help="result JSON Pointer selecting a relative output path or list of paths")
    args = parser.parse_args()
    try:
        report = run(args)
    except (OSError, ValueError, RecursionError) as exc:
        report = {"status": "errors", "errors": [str(exc)], "manual": []}
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int(bool(report["errors"]))


if __name__ == "__main__":
    sys.exit(main())
