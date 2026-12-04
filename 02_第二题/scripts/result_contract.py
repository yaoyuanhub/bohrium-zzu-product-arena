"""Construct a result from an actual case contract and explicit field mappings."""

import copy
import math
import re
from itertools import combinations
from operator import ge, gt, le, lt

from common import json_text, nonempty, require, text_list


PATHS = {"case_id": ["case_id"], "status": ["status"], "segments": ["sections"],
         "sources": ["sources"], "uncertainties": ["uncertainties"], "changes": ["change_records"]}
FIELDS = {"id": "id", "locator": "anchor", "original": "source", "translation": "translation", "pages": "pages"}
ROW_FIELDS = set(FIELDS.values()) | {"segment_id", "source_location", "target", "glossary_ids", "translation_note",
                                    "antecedent", "status", "note", "source_issue", "term_links", "review_notes"}
STATES = {"partial": "partial", "complete": "complete"}
SCHEMA_MARKERS = {"$schema", "type", "properties", "required", "$ref", "allOf", "anyOf", "oneOf", "additionalProperties"}
ANNOTATIONS = {"$schema", "$id", "$comment", "title", "description", "examples", "default", "deprecated",
               "readOnly", "writeOnly"}
CONSTRAINTS = {"type", "enum", "const", "properties", "required", "additionalProperties", "items",
               "minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum",
               "exclusiveMinimum", "exclusiveMaximum", "pattern", "uniqueItems",
               "minProperties", "maxProperties"}


def schema_for(case):
    require(isinstance(case, dict) and "case_id" in case and "output_contract" in case,
            "Case needs its original case_id and output_contract")
    require(type(case["case_id"]) in (str, int, float, bool) and case["case_id"] != "",
            "case_id must be a nonempty scalar")
    contract = case["output_contract"]
    require(isinstance(contract, (dict, str)) or type(contract) is bool, "Invalid output_contract")
    if isinstance(contract, dict):
        if "schema" in contract:
            schema = contract["schema"]
            require(isinstance(schema, dict) or type(schema) is bool, "output_contract.schema must be a schema")
            return schema
        # Other object-shaped contracts can be prose field maps.
        if SCHEMA_MARKERS & contract.keys():
            return contract
    if type(contract) is bool:
        return contract
    return None


def mapping(adapter):
    require(isinstance(adapter, dict), "Adapter must be an object")
    require(set(adapter) <= {"paths", "section_fields", "states", "base"}, "Unknown adapter field")
    paths = adapter.get("paths", PATHS)
    fields = adapter.get("section_fields", FIELDS)
    states = adapter.get("states", STATES)
    base = adapter.get("base", {})
    require(isinstance(paths, dict) and set(paths) <= set(PATHS) and
            {"case_id", "status", "segments"} <= set(paths) and
            all(path and text_list(path) for path in paths.values()), "Invalid adapter paths")
    for left, right in combinations(paths.values(), 2):
        shared = min(len(left), len(right))
        require(left[:shared] != right[:shared], "Adapter paths overlap")
    require(isinstance(fields, dict) and fields and all(nonempty(key) and isinstance(value, str) and
            value in ROW_FIELDS for key, value in fields.items()), "Invalid section_fields")
    require(isinstance(states, dict) and set(STATES) <= set(states) <= {"partial", "complete", "unreadable", "failed"} and
            all(type(value) in (str, int, float, bool) for value in states.values()) and
            states["partial"] != states["complete"], "Adapter needs distinct partial and complete states")
    require(isinstance(base, dict), "Adapter base must be an object")
    return paths, fields, states, copy.deepcopy(base)


def assign(result, path, value):
    parent = result
    for key in path[:-1]:
        parent = parent.setdefault(key, {})
        require(isinstance(parent, dict), f"Adapter base type conflicts at {key}")
    require(path[-1] not in parent, f"Adapter base contains mapped field {'/'.join(path)}")
    parent[path[-1]] = value


def same_json(left, right):
    if type(left) is bool or type(right) is bool:
        return type(left) is type(right) and left == right
    if isinstance(left, list) and isinstance(right, list):
        return len(left) == len(right) and all(same_json(x, y) for x, y in zip(left, right))
    if isinstance(left, dict) and isinstance(right, dict):
        return left.keys() == right.keys() and all(same_json(value, right[k]) for k, value in left.items())
    return left == right


def finite(value):
    return type(value) is int or (type(value) is float and math.isfinite(value))


TYPES = {"object": lambda v: isinstance(v, dict), "array": lambda v: isinstance(v, list),
         "string": lambda v: isinstance(v, str), "number": finite,
         "integer": lambda v: finite(v) and (type(v) is int or v.is_integer()),
         "boolean": lambda v: type(v) is bool, "null": lambda v: v is None}


def pointer(prefix, key):
    return prefix + "/" + str(key).replace("~", "~0").replace("/", "~1")


def subset_schema(schema, value, location, errors, unsupported):
    if type(schema) is bool:
        if not schema:
            errors.append(f"{location}: schema rejects this value")
        return
    require(isinstance(schema, dict), f"{location}: invalid schema object")
    unsupported.update(f"{location}: {key}" for key in schema.keys() - CONSTRAINTS - ANNOTATIONS)
    spec = schema.get("type")
    if spec is not None:
        allowed = spec if isinstance(spec, list) else [spec]
        require(allowed and all(isinstance(item, str) and item in TYPES for item in allowed),
                f"{location}: invalid schema type")
        if not any(TYPES[item](value) for item in allowed):
            errors.append(f"{location}: expected {spec}")
    if "enum" in schema:
        require(isinstance(schema["enum"], list) and schema["enum"], f"{location}: invalid enum")
        if not any(same_json(value, item) for item in schema["enum"]):
            errors.append(f"{location}: value outside enum")
    if "const" in schema and not same_json(value, schema["const"]):
        errors.append(f"{location}: unexpected const value")
    if isinstance(value, dict):
        required = schema.get("required", [])
        properties = schema.get("properties", {})
        require(text_list(required) and isinstance(properties, dict), f"{location}: invalid object constraints")
        errors.extend(f"{pointer(location, key)}: required field missing" for key in required if key not in value)
        for key, item in value.items():
            if key in properties:
                subset_schema(properties[key], item, pointer(location, key), errors, unsupported)
            elif "additionalProperties" in schema:
                subset_schema(schema["additionalProperties"], item, pointer(location, key), errors, unsupported)
        endpoints = ("minProperties", "maxProperties")
    elif isinstance(value, list):
        if "items" in schema:
            require(isinstance(schema["items"], (dict, bool)), f"{location}: invalid items schema")
            for index, item in enumerate(value):
                subset_schema(schema["items"], item, pointer(location, index), errors, unsupported)
        if schema.get("uniqueItems") is True and any(same_json(a, b) for a, b in combinations(value, 2)):
            errors.append(f"{location}: repeated array item")
        endpoints = ("minItems", "maxItems")
    elif isinstance(value, str):
        if "pattern" in schema:
            require(isinstance(schema["pattern"], str), f"{location}: invalid pattern")
            try:
                if not re.search(schema["pattern"], value):
                    errors.append(f"{location}: pattern mismatch")
            except re.error:
                unsupported.add(f"{location}: incompatible regular expression")
        endpoints = ("minLength", "maxLength")
    else:
        endpoints = ()
    for index, keyword in enumerate(endpoints):
        if keyword in schema:
            limit = schema[keyword]
            require(type(limit) is int and limit >= 0, f"{location}: invalid {keyword}")
            violates = len(value) < limit if index == 0 else len(value) > limit
            if violates:
                errors.append(f"{location}: {keyword}={limit}")
    if finite(value):
        comparisons = {"minimum": gt, "maximum": lt, "exclusiveMinimum": ge, "exclusiveMaximum": le}
        for keyword, compare in comparisons.items():
            if keyword in schema:
                limit = schema[keyword]
                require(finite(limit), f"{location}: invalid {keyword}")
                if compare(limit, value):
                    errors.append(f"{location}: {keyword}={limit}")


def unsupported_keywords(schema, location="$"):
    """Find unsupported constraints even in optional properties and empty arrays."""
    if type(schema) is bool:
        return set()
    require(isinstance(schema, dict), f"{location}: invalid schema")
    result = {f"{location}: {key}" for key in schema.keys() - CONSTRAINTS - ANNOTATIONS}
    for key in ("items", "additionalProperties"):
        if key in schema:
            if isinstance(schema[key], list) and key == "items":
                result.add(f"{location}: tuple validation")
            else:
                result.update(unsupported_keywords(schema[key], pointer(location, key)))
    properties = schema.get("properties", {})
    require(isinstance(properties, dict), f"{location}: invalid properties")
    for key, value in properties.items():
        result.update(unsupported_keywords(value, pointer(location, key)))
    if schema.get("$schema") not in (None, "https://json-schema.org/draft/2020-12/schema",
                                    "https://json-schema.org/draft/2019-09/schema",
                                    "http://json-schema.org/draft-07/schema#",
                                    "https://json-schema.org/draft-07/schema#"):
        result.add(f"{location}: schema dialect requires a full validator")
    return result


def validate(case, result, confirmed=False):
    schema = schema_for(case)
    if schema is None:
        return {"validator": "manual", "errors": [],
                "manual_checks": ["Compare the generated fields with the original prose or field-map contract."],
                "valid": bool(confirmed)}
    try:
        import jsonschema
        from referencing import Registry
    except ImportError:
        jsonschema = None
    if jsonschema is not None:
        validator_class = jsonschema.validators.validator_for(schema, default=None)
        if validator_class is None and (type(schema) is bool or "$schema" not in schema):
            validator_class = jsonschema.Draft202012Validator
        if validator_class is not None:
            try:
                validator_class.check_schema(schema)
                validator = validator_class(schema, registry=Registry(), format_checker=validator_class.FORMAT_CHECKER)
                errors = [f"{error.json_path}: {error.message}" for error in validator.iter_errors(result)]
                return {"validator": validator_class.__name__, "valid": not errors, "errors": errors, "manual_checks": []}
            except jsonschema.exceptions.SchemaError as exc:
                return {"validator": "jsonschema", "valid": False, "errors": [exc.message], "manual_checks": []}
            except jsonschema.exceptions.RefResolutionError as exc:
                return {"validator": "jsonschema", "valid": False, "errors": [str(exc)],
                        "manual_checks": ["Resolve missing schema references from case resources without fetching an assumed contract."]}
    errors = []
    unsupported = unsupported_keywords(schema)
    if not unsupported:
        subset_schema(schema, result, "$", errors, unsupported)
    return {"validator": "stdlib", "valid": not errors and not unsupported, "errors": errors,
            "manual_checks": sorted(unsupported)}


def build(case, adapter, alignment, report, sources, uncertainties, changes, complete, confirmed=False,
          alternative=None):
    schema_for(case)
    paths, fields, states, result = mapping(adapter)
    records = [{**row, "segment_id": row["id"], "target": row["translation"]} for row in alignment]
    segments = [{target: row[source] for target, source in fields.items() if source in row and row[source] is not None}
                for row in records if row["translation"].strip()]
    notes = copy.deepcopy(uncertainties)
    notes.extend({"note": warning} for warning in report["inventory_warnings"])
    by_id = {row["id"]: row for row in alignment}
    for issue in report["issues"]:
        if "resolution" in issue:
            continue
        row = by_id.get(issue["id"], {})
        notes.append({"id": issue["id"], "code": issue["code"], "locator": row.get("anchor"),
                      "note": row.get("note") or issue.get("detail") or issue["code"]})
    if not complete and not notes:
        notes.append({"note": "Final scope, facts and contract confirmation is pending."})
    status = states["complete"] if complete else states.get(alternative, states["partial"])
    values = dict(case_id=case["case_id"], status=status,
                  segments=segments, sources=sources, uncertainties=notes, changes=changes)
    for key, path in paths.items():
        assign(result, path, values[key])
    return result, validate(case, result, confirmed)
