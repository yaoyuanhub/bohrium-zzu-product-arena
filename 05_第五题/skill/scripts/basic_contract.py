"""Perform the default structural comparison against the original case contract."""
import json
from pathlib import Path

from caseio import TYPES, TYPE_ALIASES
from common import Invalid, nonempty, read_json, valid_id, write_json
from graph import require


def field_map(contract):
    if isinstance(contract, dict):
        raw = contract.get("properties", contract.get("fields", contract))
    else:
        raw = contract
    if isinstance(raw, dict):
        require(bool(raw), "output contract has no fields")
        require(all(nonempty(field) for field in raw), "output contract contains an unnamed field")
        return raw
    if isinstance(raw, list):
        require(bool(raw), "output contract has no fields")
        fields = {}
        for row in raw:
            if isinstance(row, str):
                key, specification = row, None
            elif isinstance(row, dict):
                key, specification = next((row[name] for name in ("name", "field", "key")
                                           if nonempty(row.get(name))), None), row
            else:
                key, specification = None, None
            require(nonempty(key), "output contract contains an unnamed field")
            require(key not in fields, f"duplicate contract field {key}")
            fields[key] = specification
        return fields
    raise Invalid("output_contract must specify original fields")


def types_in(specification):
    if isinstance(specification, dict):
        specification = specification.get("type")
    if isinstance(specification, str):
        specification = specification.split("|")
    if isinstance(specification, list):
        return [TYPE_ALIASES.get(name.strip().lower(), name.strip().lower())
                for name in specification if nonempty(name)]
    return []


def run(args):
    case, result, graph, queries, validation = (read_json(getattr(args, key)) for key in
                                               ("case", "result", "graph", "queries", "validation"))
    require(all(isinstance(item, dict) for item in (case, result, graph, queries, validation)),
            "case, result, graph, queries and validation must all be JSON objects")
    original_id = case.get("case_id")
    report = {"valid": False, "case_id": original_id, "checked_original_fields": [], "checked_typed_fields": {},
              "executed_queries": 0, "errors": [], "warnings": []}
    errors, warnings = report["errors"], report["warnings"]
    try:
        fields = field_map(case.get("output_contract"))
    except Invalid as error:
        errors.append(str(error))
        fields = {}
    report["checked_original_fields"] = sorted(fields)
    for field, specification in fields.items():
        types = types_in(specification)
        if types:
            report["checked_typed_fields"][field] = types[0] if len(types) == 1 else types
        if field not in result:
            errors.append(f"result is missing original contract field {field}")
        elif types:
            if any(kind not in TYPES for kind in types):
                warnings.append(f"{field}: review the descriptive type {types!r}")
            elif not any(TYPES[kind](result[field]) for kind in types):
                errors.append(f"{field}: expected {' or '.join(types)}")
    if not nonempty(original_id):
        errors.append("case requires case_id")
    for name, value in (("result", result), ("graph", graph), ("queries", queries)):
        if value.get("case_id") != original_id:
            errors.append(f"{name} case_id differs from the original")
    if validation.get("valid") is not True:
        errors.append("candidate build validation did not pass")
    states = [result.get(key) for key in ("status", "run_status", "state") if nonempty(result.get(key))]
    if not states:
        errors.append("result needs a nonempty status, run_status or state")
    complete = {"success", "complete", "completed", "succeeded", "ok", "完成", "成功"}
    graph_state = graph.get("status")
    if graph_state not in complete and any(state.strip().lower() in complete for state in states):
        errors.append("a non-success graph cannot be reported as complete")
    if graph.get("uncertainties") and not any(key in result for key in ("uncertainty", "uncertainties", "issues", "limitations")):
        errors.append("result omits recorded uncertainty")
    if graph.get("changes") and not any(key in result for key in ("changes", "change_records", "revision")):
        errors.append("result omits recorded changes")
    if not graph.get("conflicts"):
        warnings.append("No conflict is recorded in the candidate; confirm the underlying articles")
    entries = queries.get("queries")
    if not isinstance(entries, list) or len(entries) < 3:
        errors.append("At least three actual query result records are required")
    else:
        report["executed_queries"] = len(entries)
        serialized = json.dumps(result, ensure_ascii=False)
        seen = set()
        for row in entries:
            if not isinstance(row, dict) or not valid_id(row.get("id")):
                errors.append("a query result lacks a stable ID")
                continue
            key = row["id"]
            if key in seen:
                errors.append(f"duplicate query result ID: {key}")
            seen.add(key)
            if row.get("executed") is not True:
                errors.append(f"query {key} was not executed")
            if json.dumps(key, ensure_ascii=False) not in serialized:
                errors.append(f"query ID {key} is absent from the delivered result")
    report["valid"] = not errors
    output = Path(args.output).resolve()
    write_json(output, report)
    print(json.dumps({"valid": report["valid"], "report": str(output), "errors": len(errors)}, ensure_ascii=True))
    return 0 if report["valid"] else 2
