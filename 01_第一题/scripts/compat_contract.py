"""Completion, direct field projection and local validation for compatibility cases."""
from pathlib import Path

from contract import read, write, reject_remote_refs
from offline_schema import errors as offline_errors

DEFAULT_FIELDS = ("main_result", "evidence", "status", "uncertainty", "artifacts")
ANNOTATIONS = frozenset(("type", "description", "format", "required_artifacts", "artifacts", "files",
                         "notes", "example", "additionalProperties", "$schema", "$defs", "definitions", "title"))


def field_names(value, omit_optional=False):
    if isinstance(value, dict):
        return list(value)
    if not isinstance(value, list):
        return []
    names = []
    for entry in value:
        if isinstance(entry, str):
            names.append(entry)
        elif isinstance(entry, dict) and not (omit_optional and entry.get("required") is False):
            name = next((entry[k] for k in ("name", "field", "key") if k in entry), None)
            if isinstance(name, str) and name:
                names.append(name)
    return names


def required_fields(contract):
    if not isinstance(contract, dict):
        return field_names(contract)
    if isinstance(contract.get("required"), list):
        return field_names(contract["required"])
    if "properties" in contract or "$schema" in contract:
        return []
    for key in ("required_fields", "fields", "result_fields", "output_fields"):
        if key in contract:
            return field_names(contract[key], omit_optional=True)
    return [key for key in contract if key not in ANNOTATIONS]


def offered_fields(contract):
    names = set(required_fields(contract))
    if isinstance(contract, dict):
        properties = contract.get("properties")
        if isinstance(properties, dict):
            return names.union(properties)
        if not isinstance(contract.get("required"), list):
            for key in ("required_fields", "fields", "result_fields", "output_fields"):
                if key in contract:
                    return names.union(field_names(contract[key]))
    return names


def validate(case, candidate):
    if not isinstance(candidate, dict):
        return ["result must be a JSON object"]
    result = []
    if "case_id" not in case or candidate.get("case_id") != case["case_id"]:
        result.append("case_id missing or differs from original")
    spec = case.get("output_contract", {})
    result.extend(f"missing contract field {key}" for key in required_fields(spec) if key not in candidate)
    if isinstance(spec, dict) and ("properties" in spec or "$schema" in spec):
        try:
            reject_remote_refs(spec)
        except ValueError as error:
            return result + [str(error)]
        try:
            from jsonschema import validators
            from jsonschema.exceptions import SchemaError
        except ImportError:
            return result + offline_errors(spec, candidate)
        try:
            validator = validators.validator_for(spec)(spec)
            result.extend(f"{list(issue.absolute_path)} {issue.message}" for issue in validator.iter_errors(candidate))
        except (TypeError, ValueError, SchemaError) as error:
            result.append("inspect nonstandard contract: " + str(error))
        except Exception as error:
            # Referencing raises different public exceptions across jsonschema versions.
            if error.__class__.__module__.startswith(("referencing", "jsonschema")):
                result.append("cannot resolve schema reference: " + str(error))
            else:
                raise
    return result


def extra_fields(path, case):
    data = read(path) if path is not None else {}
    if not isinstance(data, dict):
        raise ValueError("--fields must contain an object")
    if "case_id" in data and data["case_id"] != case["case_id"]:
        raise ValueError("source case_id cannot be changed")
    return data


def finalize(case, extracted, fields, work, out):
    spec = case.get("output_contract", {})
    keys = offered_fields(spec)
    if not (isinstance(spec, dict) and spec.get("additionalProperties") is False):
        keys.update(DEFAULT_FIELDS)
    candidate = {key: extracted[key] for key in sorted(keys & extracted.keys())}
    candidate.update(extra_fields(fields, case))
    candidate["case_id"] = case["case_id"]
    issues = validate(case, candidate)
    review = {"case_id": case["case_id"], "required": required_fields(spec),
              "available": sorted(extracted), "errors": issues}
    write(work / "contract-review.json", review)
    write(work / "candidate.json", candidate)
    dest = Path(out) / "result.json"
    if not issues:
        write(dest, candidate)
        return 0
    if dest.is_file():
        try:
            previous = read(dest)
        except (OSError, ValueError):
            previous = None
        if previous is None or validate(case, previous):
            if previous is not None:
                write(work / "previous-result.json", previous)
            dest.unlink(missing_ok=True)
    print("Case needs a correction in the named fields. See", work / "contract-review.json")
    return 2
