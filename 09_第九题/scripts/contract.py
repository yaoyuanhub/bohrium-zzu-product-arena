"""Inspect case-defined result contracts and validate their mechanical subset."""
import argparse
import re
from pathlib import Path

from common import JsonFieldError, cli, escape, load, pointer_value, relative

TYPES = {"object": (dict,), "array": (list,), "string": (str,), "integer": (int,),
         "number": (int, float), "boolean": (bool,), "null": (type(None),)}
KEYWORDS = {"$schema", "$id", "title", "description", "$comment", "examples", "default",
            "type", "required", "properties", "items", "enum", "const", "additionalProperties",
            "minLength", "maxLength", "minItems", "maxItems", "pattern",
            "minimum", "maximum", "format", "x-artifact", "x-source", "x-extensions"}
SCHEMA_SHAPE = KEYWORDS - {"title", "description", "default", "examples", "format", "$comment"}
PATH_FORMATS = {"artifact-path", "relative-artifact-path", "relative-path"}
SOURCE_FORMATS = {"source-path", "input-path"}


def same_value(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same_value(a[key], b[key]) for key in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(same_value(x, y) for x, y in zip(a, b))
    return a == b


def schema_like(node):
    if not isinstance(node, dict):
        return False
    if {"$schema", "$ref", "allOf", "oneOf", "anyOf", "properties", "required"} & node.keys():
        return True
    kind = node.get("type")
    if isinstance(kind, list):
        return bool(kind) and all(isinstance(k, str) and k in TYPES for k in kind)
    return isinstance(kind, str) and kind in TYPES or any(
        key in node for key in ("enum", "const", "items", "additionalProperties"))


def schema_for(template):
    if schema_like(template):
        return template
    if isinstance(template, dict):
        if not template:
            return {"type": "object"}
        return {"type": "object", "required": list(template),
                "properties": {key: schema_for(value) for key, value in template.items()}}
    if isinstance(template, list):
        if len(template) == 1:
            return {"type": "array", "items": schema_for(template[0])}
        node = {"type": "array"}
        if template:
            node["x-template-review"] = "array with multiple examples"
        return node
    if template is None:
        return {"x-template-review": "null example, allowed types need confirmation"}
    for name, values in TYPES.items():
        if type(template) in values:
            return {"type": name}
    raise ValueError("unsupported template value")


def contract(case):
    if not isinstance(case, dict) or "case_id" not in case:
        raise ValueError("case requires case_id")
    value = case.get("output_contract")
    manual = []
    if not isinstance(value, dict) or not value:
        return {}, ["read the original output contract and task requirements"], value
    if schema_like(value):
        return value, manual, value
    for key in ("schema", "result_schema", "json_schema", "result_template", "template", "result"):
        if isinstance(value.get(key), dict):
            extras = sorted(set(value) - {key})
            if extras:
                manual.append("read contract wrapper fields: " + ", ".join(extras))
            return schema_for(value[key]), manual, value
    if any(key in value for key in ("fields", "instructions", "requirements", "artifacts",
                                     "required_files", "output_paths", "result_json")):
        return {}, ["interpret descriptive contract fields directly: " + ", ".join(sorted(value))], value
    return schema_for(value), manual, value


def check_schema(schema, value, at, errors, manual, paths):
    def error(message):
        errors.append({"at": at, "error": message})

    def review(message):
        manual.append({"at": at, "reason": message})

    if isinstance(schema, bool):
        if not schema:
            error("schema disallows this value")
        return
    if not isinstance(schema, dict):
        review("non-object schema")
        return
    extras = sorted(set(schema) - KEYWORDS - {"x-template-review"})
    if extras:
        review("unsupported schema keywords: " + ", ".join(extras))
    if "x-template-review" in schema:
        review(schema["x-template-review"])
    if "type" in schema:
        kind = schema["type"]
        kinds = [kind] if isinstance(kind, str) else kind
        if not isinstance(kinds, list) or not kinds or any(not isinstance(k, str) or k not in TYPES for k in kinds):
            review("unknown schema type")
        elif not any(type(value) in TYPES[k] for k in kinds):
            error("expected " + " or ".join(kinds))
            return
    if "const" in schema and not same_value(value, schema["const"]):
        error("value does not match const")
    if "enum" in schema:
        if not isinstance(schema["enum"], list):
            review("enum must be an array")
        elif not any(same_value(value, candidate) for candidate in schema["enum"]):
            error("value is outside enum")
    fmt = schema.get("format")
    artifact = schema.get("x-artifact") is True or isinstance(fmt, str) and fmt in PATH_FORMATS
    source = schema.get("x-source") is True or isinstance(fmt, str) and fmt in SOURCE_FORMATS
    extensions = schema.get("x-extensions", [])
    if not isinstance(extensions, list) or any(not isinstance(s, str) or not s.startswith(".") for s in extensions):
        review("x-extensions must be an array of suffixes")
        extensions = []
    if artifact and source:
        review("field declares both input and output path roles")
    elif artifact or source:
        paths[at, "source" if source else "artifact"] = extensions
    elif fmt or extensions:
        review("interpret format: " + str(fmt))
    if isinstance(value, dict):
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        if not isinstance(properties, dict) or not isinstance(required, list) or any(
                not isinstance(k, str) for k in required):
            review("malformed properties or required")
            return
        for key in required:
            if key not in value:
                errors.append({"at": at + "/" + escape(key), "error": "required field missing"})
        for key, item in value.items():
            child = properties.get(key, schema.get("additionalProperties", True))
            check_schema(child, item, at + "/" + escape(key), errors, manual, paths)
    if isinstance(value, (str, list)):
        limits = ("minLength", "maxLength") if isinstance(value, str) else ("minItems", "maxItems")
        for i, key in enumerate(limits):
            if key not in schema:
                continue
            bound = schema[key]
            if type(bound) is not int or bound < 0:
                review("invalid " + key)
            elif (len(value) < bound if i == 0 else len(value) > bound):
                error("does not satisfy " + key)
    if isinstance(value, list) and "items" in schema:
        if isinstance(schema["items"], (dict, bool)):
            for i, item in enumerate(value):
                check_schema(schema["items"], item, at + "/" + str(i), errors, manual, paths)
        else:
            review("tuple or malformed items")
    if isinstance(value, str) and "pattern" in schema:
        try:
            if not re.search(schema["pattern"], value):
                error("does not satisfy pattern")
        except (TypeError, re.error):
            review("unsupported pattern")
    if type(value) in (int, float):
        for key in ("minimum", "maximum"):
            bound = schema.get(key)
            if key in schema and type(bound) not in (int, float):
                review("invalid " + key)
            elif bound is not None and (value < bound if key == "minimum" else value > bound):
                error("does not satisfy " + key)


def check(case, result, root, pointers, input_root=None, source_pointers=()):
    schema, notes, _ = contract(case)
    manual = [{"at": "", "reason": note} for note in notes]
    errors = []
    paths = {(pointer, "artifact"): [] for pointer in pointers}
    paths.update({(pointer, "source"): [] for pointer in source_pointers})
    if not isinstance(result, dict):
        return {"errors": [{"at": "", "error": "result must be a JSON object"}],
                "manual": manual, "status": "errors"}
    if "case_id" not in result or not same_value(case["case_id"], result["case_id"]):
        errors.append({"at": "/case_id", "error": "must preserve original case_id value and type"})
    check_schema(schema, result, "", errors, manual, paths)
    verified = []
    for (pointer, role), extensions in sorted(paths.items()):
        location_root = input_root if role == "source" else root
        if location_root is None:
            manual.append({"at": pointer, "reason": "source paths require an explicit input root"})
            continue
        try:
            raw = pointer_value(result, pointer)
            values = [raw] if isinstance(raw, str) else raw
            if not isinstance(values, list):
                raise ValueError(role + " requires a relative path string or list of strings")
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            errors.append({"at": pointer, "error": role + " field: " + str(exc)})
            continue
        for i, value in enumerate(values):
            at = pointer if isinstance(raw, str) else pointer + "/" + str(i)
            try:
                path = relative(location_root, value)
                if extensions and path.suffix.lower() not in {s.lower() for s in extensions}:
                    raise ValueError("expected file extension " + " or ".join(extensions))
                with path.open("rb") as handle:
                    if not handle.read(1):
                        raise ValueError("empty " + role)
                verified.append({"at": at, "path": value, "role": role})
            except (OSError, ValueError, TypeError) as exc:
                errors.append({"at": at, "error": str(exc), "path": value})
    return {"errors": errors, "manual": manual, "verified_paths": verified,
            "status": "errors" if errors else "needs_review" if manual else "mechanical_ok"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    inspect = subs.add_parser("inspect")
    inspect.add_argument("case")
    verify = subs.add_parser("check")
    verify.add_argument("case")
    verify.add_argument("result")
    verify.add_argument("--output-root", required=True, type=Path)
    verify.add_argument("--artifact", action="append", default=[])
    verify.add_argument("--input-root", type=Path)
    verify.add_argument("--source", action="append", default=[])
    args = parser.parse_args()
    case = load(args.case)
    if args.action == "inspect":
        schema, manual, original = contract(case)
        return {"case_id": case["case_id"], "constraints": schema, "original": original,
                "manual": manual + ["read task, semantic constraints, output filenames and previews"]}, 0
    try:
        result = load(args.result)
    except JsonFieldError as exc:
        return {"errors": [{"at": exc.at, "error": str(exc)}], "manual": [], "status": "errors"}, 1
    report = check(case, result, args.output_root, args.artifact, args.input_root, args.source)
    return report, {"mechanical_ok": 0, "errors": 1, "needs_review": 3}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(cli(main))
