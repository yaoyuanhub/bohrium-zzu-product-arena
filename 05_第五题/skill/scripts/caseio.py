"""Adapt the verified artifacts to the original result contract."""
import json
import re
import xml.etree.ElementTree as ET

from common import Invalid, digest, json_bytes, nonempty, pointer_get
from graph import require

TYPES = {
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: type(value) is int,
    "number": lambda value: type(value) in (int, float),
    "boolean": lambda value: type(value) is bool,
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "null": lambda value: value is None,
}
TYPE_ALIASES = {"str": "string", "int": "integer", "float": "number", "bool": "boolean",
                "list": "array", "dict": "object", "map": "object", "text": "string"}
ARTIFACTS = {"graph.json", "query-results.json", "answers.json", "sources.json", "issues.json", "changes.json"}
STATUS_KEYS = ("status", "run_status", "state")
SUCCESS = {"success", "succeeded", "complete", "completed", "ok", "成功", "完成", "已完成"}
PARTIAL = {"partial", "partially_completed", "incomplete", "failed", "unavailable", "unknown",
           "部分完成", "部分", "失败", "无法判断"}


def same_json(left, right):
    if type(left) is not type(right):
        return False
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same_json(value, right[key]) for key, value in left.items())
    if isinstance(left, list):
        return len(left) == len(right) and all(same_json(a, b) for a, b in zip(left, right))
    return left == right


def known_status(value, settings):
    if not isinstance(value, str):
        return None
    if value == settings.get("success_value"):
        return "success"
    if value == settings.get("partial_value"):
        return "partial"
    normalized = value.strip().lower().replace(" ", "_").replace("-", "_")
    if normalized in SUCCESS:
        return "success"
    if normalized in PARTIAL:
        return "partial"
    return None


def field_spec(spec, warnings, path):
    if isinstance(spec, str):
        spec = spec.strip()
        array = re.fullmatch(r"(?:array|list)\s*(?:<|\[)\s*(\w+)\s*(?:>|\])", spec, re.I)
        if array:
            return {"type": "array", "items": field_spec(array[1], warnings, f"{path}/items")}
        kind = TYPE_ALIASES.get(spec.lower(), spec.lower())
        if kind in TYPES:
            return {"type": kind}
        warnings.add(f"{path}: review descriptive contract text: {spec}")
        return {}
    if isinstance(spec, dict):
        return spec
    if spec is not None:
        warnings.add(f"{path}: review unrecognized field specification")
    return {}


def contract_schema(contract, settings, warnings):
    required = settings.get("fields") or []
    if isinstance(contract, dict) and ("properties" in contract or isinstance(contract.get("required"), list)):
        schema = dict(contract)
    else:
        fields = contract.get("fields", contract) if isinstance(contract, dict) else contract
        declared = {}
        if isinstance(fields, list):
            for item in fields:
                if isinstance(item, str):
                    declared[item] = {}
                elif isinstance(item, dict):
                    key = next((item[name] for name in ("name", "field", "key") if nonempty(item.get(name))), None)
                    if key:
                        declared[key] = item
                    else:
                        warnings.add("Review an output field without a name.")
        elif isinstance(fields, dict):
            declared = fields
        elif nonempty(fields):
            warnings.add(f"Review descriptive output contract: {fields}")
            require(bool(required), "supply --fields for a descriptive output contract")
        else:
            require(bool(required), "supply --fields for an unrecognized output contract")
        properties = {key: field_spec(value, warnings, f"/{key}") for key, value in declared.items()}
        expected = [key for key, spec in properties.items() if spec.get("required") is not False]
        schema = {"type": "object", "properties": properties, "required": expected}
        if isinstance(contract, dict) and "fields" in contract and contract.get("additionalProperties") is False:
            schema["additionalProperties"] = False
    if required:
        schema["required"] = list(dict.fromkeys([*schema.get("required", []), *required]))
    return schema


def validate_schema(value, schema, path, errors, warnings, checks):
    if schema is True:
        return
    if schema is False:
        errors.append(f"{path}: forbidden by the contract")
        return
    schema = field_spec(schema, warnings, path)
    known = {"type", "required", "properties", "additionalProperties", "items", "enum", "const",
             "minItems", "maxItems", "minLength", "maxLength", "minimum", "maximum", "uniqueItems",
             "minProperties", "maxProperties", "pattern", "description", "title", "default", "examples",
             "$schema", "$id", "name", "key", "field"}
    for key in sorted(schema.keys() - known):
        warnings.add(f"{path}: manually review contract keyword {key}")
    kinds = schema.get("type", [])
    if isinstance(kinds, str):
        kinds = [kinds]
    if isinstance(kinds, list) and kinds:
        normalized = [TYPE_ALIASES.get(kind, kind) for kind in kinds]
        checks[path] = normalized
        if any(kind not in TYPES for kind in normalized):
            warnings.add(f"{path}: manually review contract type {normalized}")
        elif not any(TYPES[kind](value) for kind in normalized):
            errors.append(f"{path}: expected {' or '.join(normalized)}, found {type(value).__name__}")
            return
    if "const" in schema and not same_json(value, schema["const"]):
        errors.append(f"{path}: does not match the contracted constant")
    if "enum" in schema and not any(same_json(value, option) for option in schema["enum"]):
        errors.append(f"{path}: not in the permitted enum")

    bounds = []
    if isinstance(value, dict):
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        for key in required if isinstance(required, list) else []:
            if key not in value:
                errors.append(f"{path}/{key}: required field is missing")
        for key, child in value.items():
            child_path = f"{path.rstrip('/')}/{key}"
            if key in properties:
                validate_schema(child, properties[key], child_path, errors, warnings, checks)
            elif "additionalProperties" in schema:
                validate_schema(child, schema["additionalProperties"], child_path, errors, warnings, checks)
        bounds = [(len(value), "minProperties", "maxProperties")]
    elif isinstance(value, list):
        if "items" in schema:
            for number, child in enumerate(value):
                validate_schema(child, schema["items"], f"{path}/{number}", errors, warnings, checks)
        if schema.get("uniqueItems") and any(same_json(a, b) for index, a in enumerate(value) for b in value[:index]):
            errors.append(f"{path}: items must be unique")
        bounds = [(len(value), "minItems", "maxItems")]
    elif isinstance(value, str):
        bounds = [(len(value), "minLength", "maxLength")]
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errors.append(f"{path}: string does not match pattern")
    elif type(value) in (int, float):
        bounds = [(value, "minimum", "maximum")]
    for length, minimum, maximum in bounds:
        if minimum in schema and length < schema[minimum]:
            errors.append(f"{path}: below {minimum} {schema[minimum]}")
        if maximum in schema and length > schema[maximum]:
            errors.append(f"{path}: above {maximum} {schema[maximum]}")


def materialize(layout, artifacts):
    if isinstance(layout, list):
        return [materialize(value, artifacts) for value in layout]
    if not isinstance(layout, dict):
        return layout
    if "$artifact" not in layout:
        return {key: materialize(section, artifacts) for key, section in layout.items()}
    require(layout.keys() <= {"$artifact", "pointer", "reference"}, "unsupported artifact layout option")
    name = layout["$artifact"]
    require(isinstance(name, str) and name in ARTIFACTS, "artifact reference must select a current JSON artifact")
    if "reference" in layout:
        require(name == "query-results.json" and "pointer" not in layout,
                "a compact reading reference must name all of query-results.json")
        mode = layout["reference"]
        require(mode is True or mode == "object", "reference must be true or object")
        sha = digest(json_bytes(artifacts[name]))
        return {"artifact": name, "sha256": sha} if mode == "object" else f"{name}#sha256={sha}"
    return pointer_get(artifacts[name], layout.get("pointer", ""))


def all_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from all_strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from all_strings(item)


def query_arrays(value, name=""):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from query_arrays(item, key)
    elif isinstance(value, list) and (name in {"queries", "query_results", "query-results"} or
                                      any(isinstance(item, dict) and "executed" in item and "expression" in item
                                          for item in value)):
        yield value


def query_references(value):
    if isinstance(value, dict):
        if value.get("artifact") == "query-results.json":
            yield value.get("sha256")
        else:
            for item in value.values():
                yield from query_references(item)
    elif isinstance(value, list):
        for item in value:
            yield from query_references(item)
    elif isinstance(value, str) and value.startswith("query-results.json#sha256="):
        yield value.split("=", 1)[1]


def verify_delivered_queries(result, queries, answers, settings, required, errors):
    """Check root projections against this run, with an explicit compact-evidence form."""
    actual = {row["id"]: row for row in queries["queries"]}
    expected_sha = digest(json_bytes(queries))
    references = list(query_references(result))
    if any(sha != expected_sha for sha in references):
        errors.append("query evidence reference does not match this run's query-results.json")
    compact = expected_sha in references
    where = settings.get("queries_at")
    if where:
        chosen = pointer_get(result, where)
        if isinstance(chosen, list):
            containers = [chosen]
        else:
            if expected_sha not in list(query_references(chosen)):
                errors.append(f"queries_at {where}: expected a query array or its verified reference")
            containers = []
    else:
        containers = [] if where == "" else list(query_arrays(result))
    delivered = set()
    full_fields = {"id", "question", "expression", "executed", "status", "node_ids", "edge_ids",
                   "subgraph", "limitations", "scope", "responses"}
    if any("type" in row for row in actual.values()):
        full_fields.update({"type", "matches", "uncertainty"})
    for container in containers:
        local_ids = set()
        for item in container:
            if isinstance(item, dict):
                key = item.get("id")
            else:
                key = item if compact else None
            if not nonempty(key) or key not in actual:
                errors.append("result contains a query without a replayable ID")
                continue
            if key in local_ids:
                errors.append(f"duplicate result query: {key}")
            local_ids.add(key)
            delivered.add(key)
            if not isinstance(item, dict):
                continue
            row = actual[key]
            if not compact:
                absent = sorted(full_fields - item.keys())
                if absent:
                    errors.append(f"result query {key}: missing replay fields {', '.join(absent)}")
            for field, value in item.items():
                if field in row and not same_json(value, row[field]):
                    errors.append(f"result query {key}: {field} differs from replay")
            if "answer" in item and not row.get("answer"):
                errors.append(f"result query {key}: answer has no corresponding response")
    if not compact and (actual or required) and (not containers or delivered != actual.keys()):
        errors.append("result must deliver the executed queries or a verified same-round evidence reference")
    strings = list(all_strings(result))
    for row in answers["responses"]:
        if (not compact or not row["query_ids"]) and not any(row["answer"] in text for text in strings):
            errors.append(f"result omits the written answer for {row['question']}")


def final_check(case, result, graph, queries, answers, settings, legacy=False):
    errors, warnings, checks = [], set(), {}
    schema = contract_schema(case["output_contract"], settings, warnings)
    validate_schema(result, schema, "", errors, warnings, checks)
    if not isinstance(result, dict):
        return errors + ["result must be an object"], sorted(warnings), checks
    if result.get("case_id") != case["case_id"]:
        errors.append("result case_id differs from original case")
    statuses = [known_status(result[key], settings) for key in STATUS_KEYS if key in result]
    if not statuses or any(status != graph["status"] for status in statuses):
        errors.append("result status disagrees with the verified graph")
    if not legacy:
        verify_delivered_queries(result, queries, answers, settings, graph["status"] == "success", errors)
        if graph["status"] == "partial":
            missing_details = [issue["detail"] for issue in graph["issues"]]
            if not any(detail in text for text in all_strings(result) for detail in missing_details):
                errors.append("partial result must state an actual limitation from the graph")
        return errors, sorted(warnings), checks
    # Historical snapshots replay under the contract rules that produced their report.
    where = settings.get("queries_at")
    containers = list(query_arrays(result))
    if where:
        chosen = pointer_get(result, where)
        if isinstance(chosen, list):
            containers = [chosen]
        else:
            errors.append(f"queries_at {where}: expected a query array")
            containers = []
    elif where == "":
        containers = []
    actual = {item["id"]: item for item in queries["queries"]}
    for delivered in containers:
        delivered_ids = set()
        for item in delivered:
            if not isinstance(item, dict) or not nonempty(item.get("id")) or item["id"] not in actual:
                errors.append("result contains a query without a replayable ID")
                continue
            key = item["id"]
            if key in delivered_ids:
                errors.append(f"duplicate result query: {key}")
            delivered_ids.add(key)
            for field, value in item.items():
                if field in actual[key] and not same_json(value, actual[key][field]):
                    errors.append(f"result query {key}: {field} differs from replay")
        if (where or len(containers) == 1) and delivered_ids != actual.keys():
            errors.append("result query collection omits executed queries")
    if graph["status"] == "success" and not containers and where != "":
        errors.append("cannot locate result queries; use --queries-at for the original output layout")
    strings = list(all_strings(result))
    for row in answers["responses"]:
        if not any(row["answer"] in text for text in strings):
            errors.append(f"result omits the written answer for {row['question']}")
    if graph["status"] == "partial":
        missing_details = [issue["detail"] for issue in graph["issues"]]
        if not any(detail in text for detail in missing_details for text in strings):
            errors.append("partial result must state an actual limitation from the graph")
    return errors, sorted(warnings), checks


def artifact_data(graph, queries, answers):
    return {"graph.json": graph, "query-results.json": queries, "answers.json": answers,
            "sources.json": graph["sources"], "issues.json": graph["issues"], "changes.json": graph["changes"]}


def markdown_table_cell(value):
    return str(value).replace("\\", "\\\\").replace("|", r"\|").replace("\r", "").replace("\n", "<br>")


def evidence_text(refs):
    return " · ".join(f'{ref["source_id"]}/{ref["paragraph_id"]} [{ref["start"]}:{ref["end"]}] '
                      f'{ref["file"]}{ref["locator"]["value"]} “{ref["quote"]}”' for ref in refs)


def graph_markdown(graph):
    lines = [f'# Evidence graph · {graph["case_id"]}', "", f'Status: {graph["status"]}', ""]
    for source, meta in graph["sources"].items():
        lines.extend([f"## {source} · {meta.get('title', source)}", "",
                      f'{meta["status"]} · {meta["paragraph_count"]} indexed paragraphs', "",
                      "| Node | Kind | Evidence |", "| --- | --- | --- |"])
        for node in graph["nodes"]:
            refs = [ref for ref in node["evidence"] if ref["source_id"] == source]
            if refs:
                values = (f'{node["id"]} · {node["label"]}', node["kind"], evidence_text(refs))
                lines.append("| " + " | ".join(map(markdown_table_cell, values)) + " |")
        lines.extend(["", "| Relation | Attribution | Conditions | Evidence |", "| --- | --- | --- | --- |"])
        for edge in graph["edges"]:
            if edge["source_id"] == source:
                conditions = ", ".join(
                    f"{key}={value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)}"
                    for key, value in sorted(edge["qualifiers"].items())
                )
                values = (f'{edge["local_from"]} → {edge["relation"]} → {edge["local_to"]}',
                          f'{edge["voice"]}/{edge["polarity"]}', conditions, evidence_text(edge["evidence"]))
                lines.append("| " + " | ".join(map(markdown_table_cell, values)) + " |")
        lines.append("")
    for heading, field, description in (("Alignments", "alignments", "reason"),
                                         ("Conflicts", "conflicts", "detail"), ("Limitations", "issues", "detail"),
                                         ("Changes", "changes", "details")):
        if graph[field]:
            lines.extend([f"## {heading}", ""])
            lines.extend(f'- {entry[description]}' for entry in graph[field])
            lines.append("")
    return "\n".join(lines).encode("utf-8")


def query_markdown(queries):
    lines = [f'# Query results · {queries["case_id"]}', ""]
    for row in queries["queries"]:
        lines.extend([f'## {row["id"]} · {row["question"]}', "", f'Status: {row["status"]}', ""])
        if row.get("answer"):
            lines.extend([row["answer"], ""])
        for entry in row["subgraph"]["edges"] or row["subgraph"]["nodes"]:
            lines.append(f'- {entry["id"]} · {evidence_text(entry["evidence"])}')
        for limitation in row["limitations"]:
            lines.append(f"- {limitation}")
        lines.append("")
    return "\n".join(lines).encode("utf-8")


def graphml(graph):
    root = ET.Element("graphml", {"xmlns": "http://graphml.graphdrawing.org/xmlns"})
    modern = "schema_version" in graph
    fields = (("case_id", "graph"), ("label", "node"), ("members", "node"),
                               ("evidence", "all"), ("relation", "edge"), ("qualifiers", "edge"),
                               ("source_id", "edge"), ("voice", "edge"), ("polarity", "edge"),
                               ("local_endpoints", "edge"))
    if modern:
        fields += (("type", "node"), ("scope", "node"), ("predicate", "edge"), ("conditions", "edge"),
                   ("claim_mode", "edge"), ("evidence_strength", "edge"))
    for identifier, target in fields:
        ET.SubElement(root, "key", {"id": identifier, "for": target, "attr.name": identifier, "attr.type": "string"})
    body = ET.SubElement(root, "graph", {"id": "G", "edgedefault": "directed"})

    def data(parent, key, value):
        ET.SubElement(parent, "data", {"key": key}).text = (
            value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
        )

    data(body, "case_id", graph["case_id"])
    for node in graph["nodes"]:
        item = ET.SubElement(body, "node", {"id": node["id"]})
        data(item, "label", node["label"])
        data(item, "members", node["member_ids"])
        data(item, "evidence", node["evidence"])
        if modern:
            for key in ("type", "scope"):
                data(item, key, node[key])
    for edge in graph["edges"]:
        item = ET.SubElement(body, "edge", {"id": edge["id"], "source": edge["from"], "target": edge["to"]})
        for key in ("relation", "qualifiers", "source_id", "voice", "polarity", "evidence"):
            data(item, key, edge[key])
        if modern:
            for key in ("predicate", "conditions", "claim_mode", "evidence_strength"):
                data(item, key, edge[key])
        data(item, "local_endpoints", [edge["local_from"], edge["local_to"]])
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)
