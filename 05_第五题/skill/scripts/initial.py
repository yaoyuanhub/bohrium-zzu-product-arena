"""Prepare a truthful case-only checkpoint before any paper is indexed."""
from pathlib import Path

from caseio import STATUS_KEYS, all_strings, contract_schema, field_spec, known_status, validate_schema
from common import Invalid, decode_json, digest, nonempty, pointer_get
from graph import require

INITIAL_NOTE = ("已读取 case.json、task.md 和输出合同。论文尚未索引，"
                "实体、关系、原文证据、查询和逐问答复均待核实。")
INITIAL_NOTES = (INITIAL_NOTE, "已读案例、任务和合同。论文与证据待核实。")
PARTIAL_CODES = ("partial", "incomplete", "partially_completed", "部分完成", "部分")
NOTE_FIELDS = {"uncertainty", "issues", "limitations", "notes", "limitations_note",
               "reason", "status_reason", "message", "detail", "next_step"}
DATA_FIELDS = {"queries", "query_results", "query-results", "nodes", "edges", "evidence",
               "paths", "alignments", "conflicts", "responses", "answers", "subgraph"}


def read_case_and_task(path):
    path = Path(path).resolve()
    case_bytes = path.read_bytes()
    task_bytes = path.with_name("task.md").read_bytes()
    case = decode_json(case_bytes)
    task_bytes.decode("utf-8-sig")
    require(isinstance(case, dict) and nonempty(case.get("case_id")) and "output_contract" in case,
            "case.json needs a case_id and output_contract")
    return case, {"case_sha256": digest(case_bytes), "task_sha256": digest(task_bytes)}


def allowed_field(schema, key):
    return key in schema.get("properties", {}) or schema.get("additionalProperties", True) is not False


def conforms(value, spec):
    errors = []
    validate_schema(value, spec, "", errors, set(), {})
    return not errors


def has_intake_note(value):
    return any(text in INITIAL_NOTES for text in all_strings(value))


def initial_state_value(spec, settings):
    for value in (settings.get("partial_value"), spec.get("const"), *spec.get("enum", []), *PARTIAL_CODES):
        if (value in PARTIAL_CODES or value == settings.get("partial_value")) and (
                known_status(value, settings) == "partial" and conforms(value, spec)):
            return value
    raise ValueError("output contract has no supported partial state; use --partial-value for a custom code")


def placeholder(key, spec, settings):
    spec = field_spec(spec, set(), key)
    types = spec.get("type", [])
    if isinstance(types, str):
        types = [types]
    if key in NOTE_FIELDS:
        for note in INITIAL_NOTES:
            for value in ([note], note, {"detail": note}):
                if conforms(value, spec):
                    return value
    if key in {"query_evidence", "query_reference", "query_results"} and "string" in types and conforms("", spec):
        return ""
    if "const" in spec and key not in DATA_FIELDS:
        return spec["const"]
    if not types or any(kind in types for kind in ("object", "dict", "map")):
        fields = spec.get("properties", {})
        required = spec.get("required", [])
        try:
            result = {name: placeholder(name, fields.get(name, {}), settings)
                      for name in (required if isinstance(required, list) else [])}
        except ValueError:
            if "null" not in types or not conforms(None, spec):
                raise
            return None
        else:
            for name in ("nodes", "edges") if key in {"graph", "evidence_graph"} else ():
                if allowed_field(spec, name):
                    result.setdefault(name, [])
            if (types or result or key in {"graph", "evidence_graph", "sources", "coverage"}) and conforms(result, spec):
                return result
    for value in ([], None):
        if conforms(value, spec):
            return value
    if "count" in key.lower() and conforms(0, spec):
        return 0
    raise ValueError(f"cannot infer an honest initial value for {key}; provide --initial-layout")


def propose_initial(case, settings):
    schema = contract_schema(case["output_contract"], settings, set())
    fields = schema.get("properties", {})
    state_fields = [key for key in STATUS_KEYS if key in fields or key in schema.get("required", [])]
    if not state_fields and allowed_field(schema, "status"):
        state_fields = ["status"]
    require(bool(state_fields), "output contract does not allow an initial status field")
    result = {"case_id": case["case_id"],
              **{key: initial_state_value(fields.get(key, {}), settings) for key in state_fields}}
    for key in schema.get("required", []):
        if key not in result:
            result[key] = placeholder(key, fields.get(key, {}), settings)
    if not has_intake_note(result):
        for key in (*[name for name in fields if name in NOTE_FIELDS], "uncertainty"):
            if allowed_field(schema, key):
                try:
                    value = placeholder(key, fields.get(key, {}), settings)
                except ValueError:
                    continue
                if has_intake_note(value):
                    result[key] = value
                    break
    return result


def unverified_content(value):
    if isinstance(value, dict):
        for key, child in value.items():
            if key in DATA_FIELDS and child:
                return True
            if unverified_content(child):
                return True
    elif isinstance(value, list):
        return any(unverified_content(child) for child in value)
    return False


def inspect_initial(case, result, settings):
    report = {"valid": False, "kind": "initial", "case_id": case["case_id"], "status": "partial",
              "query_count": 0, "response_count": 0, "errors": [], "warnings": [], "checked_fields": {}}
    warnings = set()
    schema = contract_schema(case["output_contract"], settings, warnings)
    errors = report["errors"]
    validate_schema(result, schema, "", errors, warnings, report["checked_fields"])
    if not isinstance(result, dict):
        errors.append("initial result must be an object")
    else:
        if result.get("case_id") != case["case_id"]:
            errors.append("initial case_id differs from original case")
        states = [known_status(result[key], settings) for key in STATUS_KEYS if key in result]
        if not states or any(state != "partial" for state in states):
            errors.append("initial result must declare a contracted partial state")
        if not has_intake_note(result):
            errors.append("initial result needs the verified intake note and its explicit evidence gap")
        if unverified_content(result):
            errors.append("initial result contains evidence, answers or queries before reading the papers")
        if settings.get("queries_at"):
            try:
                if pointer_get(result, settings["queries_at"]):
                    errors.append("initial result has data at the configured query location")
            except Invalid:
                # An optional query field can remain absent before any query is run.
                pass
    report["warnings"] = sorted(warnings)
    report["valid"] = not errors
    return report
