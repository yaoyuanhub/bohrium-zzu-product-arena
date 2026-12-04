"""A local JSON Schema subset for compatibility validation without jsonschema."""
import re

from contract import resolve_local_ref

TYPES = {
    "object": (dict,), "array": (list,), "string": (str,), "boolean": (bool,),
    "integer": (int,), "number": (int, float), "null": (type(None),),
}
INFO = {"$schema", "$defs", "definitions", "$id", "$comment", "type", "title", "description",
        "default", "examples", "deprecated", "readOnly", "writeOnly"}
SUPPORTED = {"$ref", "properties", "required", "additionalProperties", "items", "enum", "const",
             "allOf", "anyOf", "oneOf", "not", "if", "then", "else", "minLength", "maxLength",
             "minItems", "maxItems", "uniqueItems", "minProperties", "maxProperties", "pattern",
             "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "multipleOf"}
LIMITS = {
    "minLength": (str, len, lambda a, b: a >= b), "maxLength": (str, len, lambda a, b: a <= b),
    "minItems": (list, len, lambda a, b: a >= b), "maxItems": (list, len, lambda a, b: a <= b),
    "minProperties": (dict, len, lambda a, b: a >= b), "maxProperties": (dict, len, lambda a, b: a <= b),
}


def same(a, b):
    if isinstance(a, bool) or isinstance(b, bool):
        return type(a) is type(b) and a == b
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(a[k], b[k]) for k in a)
    return a == b


def errors(root, value):
    def check(schema, item, path, stack):
        if isinstance(schema, bool):
            return [] if schema else [f"{path} rejected by contract"]
        if not isinstance(schema, dict):
            raise ValueError("expected an object or boolean schema")
        unknown = schema.keys() - INFO - SUPPORTED
        if unknown:
            raise ValueError("install jsonschema to check " + ", ".join(sorted(unknown)))
        tag = (id(schema), id(item))
        if tag in stack:
            raise ValueError("circular reference at " + str(path))
        stack = stack | {tag}
        problems = []
        def issue(message):
            problems.append(f"{path} {message}")

        if "$ref" in schema:
            problems.extend(check(resolve_local_ref(root, schema["$ref"]), item, path, stack))
            if str(root.get("$schema", "")).endswith(("draft-07/schema#", "draft-06/schema#", "draft-04/schema#")):
                return problems
        type_names = schema.get("type")
        if type_names:
            type_names = [type_names] if isinstance(type_names, str) else type_names
            if not any(type(item) in TYPES.get(k, ()) or (k == "integer" and type(item) is float and item.is_integer())
                       for k in type_names):
                issue("wrong type, expected " + ", ".join(type_names))
        if "const" in schema and not same(item, schema["const"]):
            issue("does not match const")
        if "enum" in schema and not any(same(item, v) for v in schema["enum"]):
            issue("not an allowed value")
        if isinstance(item, dict):
            props = schema.get("properties", {})
            for key in schema.get("required", ()):
                if key not in item:
                    issue(f"{key!r} is a required property")
            for key, v in item.items():
                shape = props.get(key, schema.get("additionalProperties", True))
                problems.extend(check(shape, v, path + [key], stack))
        if isinstance(item, list):
            if "items" in schema:
                for index, v in enumerate(item):
                    problems.extend(check(schema["items"], v, path + [index], stack))
            if schema.get("uniqueItems") and any(same(a, b) for i, a in enumerate(item) for b in item[i+1:]):
                issue("contains duplicate items")
        if isinstance(item, str) and "pattern" in schema and re.search(schema["pattern"], item) is None:
            issue("does not match pattern")
        for key, (typ, size, compare) in LIMITS.items():
            if key in schema and isinstance(item, typ) and not compare(size(item), schema[key]):
                issue(f"does not meet {key}")
        if type(item) in (int, float):
            comparisons = {"minimum": lambda v: item >= v, "maximum": lambda v: item <= v,
                           "exclusiveMinimum": lambda v: item > v, "exclusiveMaximum": lambda v: item < v,
                           "multipleOf": lambda v: v > 0 and abs(item/v - round(item/v)) < 1e-10}
            for key, compare in comparisons.items():
                if key in schema and not compare(schema[key]):
                    issue(f"does not meet {key}")
        for branch in schema.get("allOf", ()):
            problems.extend(check(branch, item, path, stack))
        for key in ("anyOf", "oneOf"):
            if key in schema:
                passed = sum(not check(branch, item, path, stack) for branch in schema[key])
                if passed == 0 or (key == "oneOf" and passed != 1):
                    issue(f"does not satisfy {key}")
        if "not" in schema and not check(schema["not"], item, path, stack):
            issue("matches an excluded schema")
        if "if" in schema:
            branch = "else" if check(schema["if"], item, path, stack) else "then"
            if branch in schema:
                problems.extend(check(schema[branch], item, path, stack))
        return problems

    try:
        return check(root, value, [], frozenset())
    except (KeyError, TypeError, ValueError, re.error) as error:
        return [f"offline schema check incomplete: {error}"]
