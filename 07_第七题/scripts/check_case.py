"""Project real output fields and check the case contract recursively."""
import re

from common import Problem, inside

TYPE_NAMES = {"string": str, "boolean": bool, "integer": int, "number": (int, float),
              "array": list, "object": dict, "null": type(None), "file": str, "path": str,
              "list": list, "dict": dict, "str": str, "bool": bool, "int": int,
              "float": (int, float), "json": (dict, list)}


def schema(contract):
    if not contract:
        return {}
    if isinstance(contract, list):
        return {"type": "object", "required": contract}
    if not isinstance(contract, dict):
        raise Problem("Output contract must give a field list or schema")
    if "schema" in contract and isinstance(contract["schema"], dict):
        return schema(contract["schema"])
    if any(k in contract for k in ("properties", "type", "additionalProperties", "$schema", "allOf", "oneOf", "anyOf")):
        return contract
    if "fields" in contract:
        fields = contract["fields"]
        if isinstance(fields, list):
            properties, required = {}, []
            for row in fields:
                if isinstance(row, str):
                    properties[row] = {}
                    required.append(row)
                else:
                    field = row.get("name", row.get("field", row.get("path")))
                    if not field:
                        raise Problem("Output contract field has no name")
                    properties[field] = row
                    if row.get("required", True):
                        required.append(field)
        else:
            properties = {key: descriptor(value) for key, value in fields.items()}
            required = [key for key, value in fields.items() if not isinstance(value, dict) or value.get("required", True)]
        return {"type": "object", "properties": properties, "required": required,
                "additionalProperties": contract.get("allow_extra", True)}
    if "required" in contract or "required_fields" in contract:
        fields = contract.get("required_fields", contract.get("required", []))
        if isinstance(fields, dict):
            return schema({"fields": fields})
        return {"type": "object", "required": fields}
    identified = {key: descriptor(value) for key, value in contract.items()
                  if isinstance(value, dict) or isinstance(value, str) and value in TYPE_NAMES}
    return {"type": "object", "required": list(identified), "properties": identified} if identified else {}


def descriptor(value):
    if isinstance(value, str):
        return {"type": value} if value in TYPE_NAMES else {}
    if isinstance(value, dict):
        return value if any(key in value for key in ("type", "properties", "required", "items", "enum", "format")) else schema(value)
    if isinstance(value, list):
        return {"type": "array", "items": descriptor(value[0])} if len(value) == 1 else {"enum": value}
    return {}


def dig(data, path):
    keys = [key.replace("~1", "/").replace("~0", "~") for key in path.split("/")[1:]] if path.startswith("/") else path.split(".")
    for key in keys:
        if isinstance(data, list) and key.isdigit():
            data = data[int(key)]
        else:
            data = data[key]
    return data


def assign(data, path, value):
    keys = [k.replace("~1", "/").replace("~0", "~") for k in path.split("/")[1:]] if path.startswith("/") else path.split(".")
    for key in keys[:-1]:
        data = data.setdefault(key, {})
    data[keys[-1]] = value


def project(value, spec):
    if isinstance(value, list):
        return [project(sub, descriptor(spec.get("items", {}))) for sub in value]
    if not isinstance(value, dict):
        return value
    properties = spec.get("properties", {})
    named = set(properties) | set(spec.get("required", []))
    return {key: project(v, descriptor(properties.get(key, {}))) for key, v in value.items()
            if spec.get("additionalProperties") is not False or key in named}


def type_matches(value, expected):
    expected = TYPE_NAMES.get(expected)
    if expected is None:
        return False
    return type(value) in (expected if isinstance(expected, tuple) else (expected,))


def validate(value, spec, out, path="$"):
    spec = descriptor(spec) if not isinstance(spec, dict) else spec
    issues = []
    expected = spec.get("type")
    if expected and not any(type_matches(value, option) for option in (expected if isinstance(expected, list) else [expected])):
        return [f"{path}: expected {expected}, found {type(value).__name__}"]
    if "enum" in spec and not any(value == member and type(value) is type(member) for member in spec["enum"]):
        issues.append(f"{path}: outside contract enum")
    if "const" in spec and (type(value) is not type(spec["const"]) or value != spec["const"]):
        issues.append(f"{path}: mismatched constant")
    for rule in ("allOf", "anyOf", "oneOf"):
        if rule in spec:
            options = [not validate(value, sub, out, path) for sub in spec[rule]]
            if not (all(options) if rule == "allOf" else any(options) if rule == "anyOf" else sum(options) == 1):
                issues.append(f"{path}: violates {rule}")
    if isinstance(value, dict):
        for key in spec.get("required", []):
            try:
                dig(value, key) if key not in value else value[key]
            except (KeyError, TypeError, IndexError):
                issues.append(f"{path}.{key}: required")
        properties = spec.get("properties", {})
        for key, entry in value.items():
            if key in properties:
                issues.extend(validate(entry, descriptor(properties[key]), out, path+"."+key))
            elif spec.get("additionalProperties") is False and key not in spec.get("required", []):
                issues.append(f"{path}.{key}: additional field")
            elif isinstance(spec.get("additionalProperties"), dict):
                issues.extend(validate(entry, spec["additionalProperties"], out, path+"."+key))
    if isinstance(value, list):
        if len(value) < spec.get("minItems", 0) or len(value) > spec.get("maxItems", len(value)):
            issues.append(f"{path}: invalid array length")
        for i, element in enumerate(value):
            issues.extend(validate(element, descriptor(spec.get("items", {})), out, f"{path}[{i}]"))
    if isinstance(value, str):
        if len(value) < spec.get("minLength", 0) or "pattern" in spec and not re.search(spec["pattern"], value):
            issues.append(f"{path}: invalid text value")
        if (isinstance(expected, str) and expected in {"file", "path"}) or spec.get("format") in {"file", "path", "relative-path"}:
            try:
                if not inside(out, value).is_file():
                    issues.append(f"{path}: artifact missing")
            except Problem as exc:
                issues.append(f"{path}: {exc}")
    return issues


def result(case, facts, plan, out):
    rule = schema(case.get("output_contract", {}))
    if rule.get("additionalProperties") is False:
        rule = dict(rule, properties={"case_id": {}, **rule.get("properties", {})})
    payload = dict(facts)
    for field, source in plan.get("contract_map", {}).items():
        if field == "case_id":
            raise Problem("The original case_id cannot be remapped")
        assign(payload, field, dig(facts, source))
    for field, value in plan.get("contract_values", {}).items():
        if field in facts or field in plan.get("contract_map", {}):
            raise Problem(f"Contract value cannot replace measured field {field}")
        assign(payload, field, value)
    if plan.get("status_map"):
        original = payload.get("status")
        payload["status"] = plan["status_map"].get(original, original)
    payload = project(payload, rule)
    payload["case_id"] = case["case_id"]
    return payload, validate(payload, rule, out)
