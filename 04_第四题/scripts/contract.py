"""Map the ledger into the requested result contract and verify consistency."""
import re
from quantities import Quantity, equivalent, quantities
from numeric import dec
from science import EFFECT, MODAL

STANDARD = {"case_id", "status", "answers", "findings", "evidence", "sources", "uncertainty", "changes"}
ALIASES = {"claims": "findings", "assertions": "findings", "answer": "answers",
           "evidence_table": "evidence", "references": "sources", "limitations": "uncertainty",
           "verifications":"verdicts","decisions":"verdicts"}
TYPE_NAMES = {"string", "number", "integer", "boolean", "object", "array", "null"}
TYPE_ALIAS = {"str": "string", "int": "integer", "float": "number", "bool": "boolean",
              "dict": "object", "list": "array"}


def contract(case, exact=False):
    original = case.get("output_contract", {})
    raw = original if isinstance(original, dict) else {}
    schema = raw.get("schema", raw.get("json_schema"))
    if not isinstance(schema, dict):
        if "properties" in raw or "$schema" in raw or "$ref" in raw:
            schema = raw
        else:
            schema = {}
    fields = raw.get("fields", original if isinstance(original, list) else raw.get("required_fields", {}))
    if not fields and not schema:
        candidates = {key: value for key, value in raw.items() if
                      isinstance(value, dict) and ("type" in value or "enum" in value) or
                      isinstance(value, str) and value in TYPE_NAMES | TYPE_ALIAS.keys()}
        fields = candidates
    if isinstance(fields, list):
        fields = {item if isinstance(item, str) else item.get("name", item.get("field")):
                  {} if isinstance(item, str) else item for item in fields if isinstance(item, (str, dict))}
        fields.pop(None, None)
    fields = fields if isinstance(fields, dict) else {}
    props = dict(schema.get("properties", {}))
    for field, rule in fields.items():
        if isinstance(rule, str):
            rule = {"type": TYPE_ALIAS.get(rule, rule)} if rule in TYPE_NAMES | TYPE_ALIAS.keys() else {}
        if isinstance(rule, dict):
            props.setdefault(field, {k: v for k, v in rule.items() if k not in {"name", "field", "required"}})
    status_enum = raw.get("allowed_statuses", raw.get("statuses"))
    if isinstance(status_enum, list):
        props.setdefault("status", {})["enum"] = status_enum
    required = schema.get("required", raw.get("required"))
    if required is None:
        required = [] if schema else [k for k, v in fields.items() if not isinstance(v, dict) or v.get("required", True)]
    required = list(dict.fromkeys(["case_id"] + list(required or [])))
    for key in required:
        props.setdefault(key, {})
    if not fields and not schema and len(required) == 1:
        required = ["case_id", "status"]
    if schema:
        schema = dict(schema)
        schema["required"] = required
        schema["properties"] = props
    allowed = set(props) if (props or len(required) > 2) and (exact or schema.get("additionalProperties") is False
              or raw.get("additionalProperties") is False or raw.get("closed") is True or fields and not schema) else None
    files = raw.get("output_files", raw.get("files", case.get("output_files", [])))
    if isinstance(files, dict):
        files = list(files)
    files = [item.get("path", item.get("name", item.get("file"))) if isinstance(item, dict) else item
             for item in files] if isinstance(files, list) else []
    if any(not isinstance(f, str) or not f for f in files):
        raise ValueError("Malformed declared output file list")
    result_name = raw.get("result_file", next((f for f in files if f.rsplit("/", 1)[-1] == "result.json"), "result.json"))
    return {"case_id": case["case_id"], "output_contract": original, "required": required,
            "allowed": sorted(allowed) if allowed is not None else None,
            "properties": props, "schema": schema, "files": files, "result_file": result_name}


def at(path, message):
    return {"at": path, "error": message}


def fallback(value, rule, path="$"):
    if not isinstance(rule, dict):
        return [at(path, "Boolean or invalid schema requires jsonschema")] if rule is not True else []
    errors = []
    unsupported = set(rule) & {"oneOf", "anyOf", "allOf", "not", "$ref", "$dynamicRef", "if",
                              "contains", "patternProperties", "propertyNames", "dependentRequired",
                              "dependentSchemas", "unevaluatedProperties", "prefixItems"}
    if unsupported:
        errors.append(at(path, "Full schema validation required for " + ", ".join(sorted(unsupported))))
    kinds = {"string": isinstance(value, str), "integer": type(value) is int,
             "number": type(value) in (int, float), "boolean": type(value) is bool,
             "object": isinstance(value, dict), "array": isinstance(value, list), "null": value is None}
    expected = rule.get("type")
    if expected and not any(kinds.get(k, False) for k in (expected if isinstance(expected, list) else [expected])):
        return errors + [at(path, f"expected {expected}")]
    if "enum" in rule and not any(same(value, member) for member in rule["enum"]):
        errors.append(at(path, "value outside required enum"))
    if "const" in rule and not same(value, rule["const"]):
        errors.append(at(path, "value disagrees with const"))
    if isinstance(value, dict):
        properties = rule.get("properties", {})
        errors.extend(at(f"{path}.{key}", "required field missing") for key in rule.get("required", []) if key not in value)
        for key, item in value.items():
            child = properties.get(key, rule.get("additionalProperties", True))
            errors.extend([at(f"{path}.{key}", "unexpected field")] if child is False else fallback(item, child, f"{path}.{key}"))
    if isinstance(value, list):
        for i, item in enumerate(value):
            errors.extend(fallback(item, rule.get("items", {}), f"{path}[{i}]"))
        if len(value) < rule.get("minItems", 0) or len(value) > rule.get("maxItems", float("inf")):
            errors.append(at(path, "array length outside bounds"))
        if rule.get("uniqueItems") and any(same(item, other) for i, item in enumerate(value) for other in value[:i]):
            errors.append(at(path, "duplicate array item"))
    if isinstance(value, str):
        if len(value) < rule.get("minLength", 0) or len(value) > rule.get("maxLength", float("inf")):
            errors.append(at(path, "string length outside bounds"))
        if "pattern" in rule and not re.search(rule["pattern"], value):
            errors.append(at(path, "value does not match pattern"))
    if type(value) in (int, float):
        if not rule.get("minimum", -float("inf")) <= value <= rule.get("maximum", float("inf")):
            errors.append(at(path, "numeric value outside bounds"))
        if not rule.get("exclusiveMinimum", -float("inf")) < value < rule.get("exclusiveMaximum", float("inf")):
            errors.append(at(path, "numeric value outside exclusive bounds"))
    return errors


def same(a, b):
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(same(v, b[k]) for k, v in a.items())
    if isinstance(a, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    return a == b


def shape(result, spec):
    if not isinstance(result, dict):
        return [at("$", "result must be an object")], "field_checks"
    errors = []
    if not same(result.get("case_id"), spec["case_id"]):
        errors.append(at("$.case_id", "must match case_id value and type"))
    if spec["schema"]:
        try:
            import jsonschema
        except ImportError:
            return errors + fallback(result, spec["schema"]), "fallback_field_checks_only"
        from referencing import Registry
        validator_type = jsonschema.validators.validator_for(spec["schema"])
        try:
            validator_type.check_schema(spec["schema"])
            validator = validator_type(spec["schema"], registry=Registry(),
                                       format_checker=validator_type.FORMAT_CHECKER)
            for issue in validator.iter_errors(result):
                errors.append(at(issue.json_path, issue.message))
        except Exception as exc:
            errors.append(at("$", f"schema could not be fully evaluated: {exc}"))
        if spec["allowed"] is not None:
            errors.extend(at(f"$.{key}", "unexpected top-level field")
                          for key in result.keys() - set(spec["allowed"]))
        return errors, "jsonschema"
    rule = {"properties": spec["properties"], "required": spec["required"],
            "additionalProperties": spec["allowed"] is None}
    return errors + fallback(result, rule), "field_checks"


def substitute(value, ledger, path="$"):
    if isinstance(value, dict):
        return {key: substitute(item, ledger, f"{path}.{key}") for key, item in value.items()}
    if isinstance(value, list):
        return [substitute(item, ledger, f"{path}[{i}]") for i, item in enumerate(value)]
    if isinstance(value, str) and value.startswith("@") and re.search(r"\.(?:claim_ids?|finding_ids?|assertion_ids?)(?:\[|$)", path):
        name = value[1:]
        if name not in ledger["local_ids"]:
            raise ValueError(f"{path}: unknown, duplicate or rejected local claim @{name}")
        return ledger["local_ids"][name]
    return value


def matching_claim(item, canonical, path):
    errors = []
    for key in ("subject", "relation", "object", "statement", "qualifiers", "interpretation",
                "confidence", "basis", "measurement", "derivation", "table_selection", "quantity_checks",
                "validation_status"):
        if key in item and (key not in canonical or not same(item[key], canonical[key])):
            errors.append(at(f"{path}.{key}", "value differs from the compiled claim"))
    for key in ("evidence", "evidence_ids"):
        for ev in item.get(key, []) if isinstance(item.get(key), list) else []:
            permitted = [e for e in canonical["evidence"] if e["id"] == (ev.get("id") if isinstance(ev, dict) else ev)]
            if not permitted or isinstance(ev, dict) and not any(
                    all(k in record and same(v, record[k]) for k, v in ev.items()) for record in permitted):
                errors.append(at(f"{path}.{key}", "anchor or role differs from this claim's evidence"))
    return errors


def answer_consistency(node, owned, claims, path):
    answer = node.get("answer")
    if not isinstance(answer, str) or not owned:
        return []
    rows = [claims[cid] for cid in sorted(owned)]
    failures = []
    if all(row["interpretation"] == "hypothesis" for row in rows) and EFFECT.search(answer) and not MODAL.search(answer):
        failures.append(at(f"{path}.answer", "answer removes the hypothesis qualifier from its cited claims"))
    permitted = [q for row in rows for field in ("statement", "object") for q in quantities(row[field])]
    for row in rows:
        operands = row.get("derivation", {})
        for value in (row.get("measurement"), operands.get("target"), operands.get("reference")):
            if value:
                permitted.append(Quantity(dec(value["value"]), value["unit"], "exact", None, ""))
    for q in quantities(answer):
        if permitted and not any(equivalent(source, q) for source in permitted):
            failures.append(at(f"{path}.answer", f"quantity {q.original!r} is absent from the cited claims or computations"))
    return failures


def consistency(result, ledger):
    if not isinstance(result, dict):
        return []
    errors = []
    claims = {row["id"]: row for row in ledger["findings"]}
    anchors = {row["id"]: row for row in ledger["evidence"]}
    sources = {row["id"]: row for row in ledger["sources"]}
    metadata_anchors = {}
    for source in sources.values():
        for anchor in source.get("anchors", {}).values():
            metadata_anchors.setdefault(anchor["id"], []).append(anchor)
            anchors.setdefault(anchor["id"], anchor)
    represented_claims, represented_anchors, referenced_claims, referenced_anchors = set(), set(), set(), set()
    has_status = isinstance(result.get("status"), str) and result["status"] in {"success", "partial", "undetermined", "failed", "refused"}
    if has_status and result["status"] != ledger["status"]:
        errors.append(at("$.status", "status differs from the compiled status"))
    if "status" in result and not has_status and ledger["status"] != "success":
        errors.append(at("$.status", "unresolved work requires the compiled partial or undetermined status"))
    pending = set(ledger.get("pending_claim_ids", []))
    eligible = set(claims) - pending
    for field in ("findings", "claims", "assertions"):
        if not isinstance(result.get(field), list):
            continue
        for i, row in enumerate(result[field]):
            if isinstance(row, dict) and {"statement", "subject", "object", "relation"} & row.keys():
                if not isinstance(row.get("id"), str) or row["id"] not in claims:
                    errors.append(at(f"$.{field}[{i}]", "scientific assertion lacks a compiled claim ID"))

    def visit(node, path, owned=None):
        if isinstance(node, list):
            for i, item in enumerate(node):
                visit(item, f"{path}[{i}]", owned)
        elif isinstance(node, dict):
            if re.search(r"\.uncertainty\[\d+\]\.locations(?:\[|$)", path):
                return  # Diagnostic locations may reference rejected drafts outside the compiled evidence table.
            entry = node.get("id")
            if isinstance(entry, str) and entry.startswith("C-"):
                if entry not in claims:
                    errors.append(at(path, "unknown claim ID"))
                else:
                    owned = {entry}
                    represented_claims.add(entry)
                    errors.extend(matching_claim(node, claims[entry], path))
            elif isinstance(entry, str) and entry.startswith("E-"):
                if entry not in anchors:
                    errors.append(at(path, "unknown evidence ID"))
                else:
                    references = anchors[entry]
                    allowed_evidence = [ev for claim in owned or claims for ev in claims[claim]["evidence"] if ev["id"] == entry]
                    standalone = [references, *metadata_anchors.get(entry, [])]
                    variants = allowed_evidence + (standalone if not owned else [])
                    if not any(all(k in ref and same(v, ref[k]) for k, v in node.items()) for ref in variants):
                        errors.append(at(path, "evidence fields or role differ from the ledger"))
                    if {"file", "locator", "source_sha256"} <= node.keys() and ("exact" in node or "region" in node):
                        represented_anchors.add(entry)
            if isinstance(entry, str) and re.fullmatch(r"S[1-9]\d*", entry) and "file" in node:
                if entry not in sources or any(k in sources[entry] and not same(v, sources[entry][k]) for k, v in node.items()):
                    errors.append(at(path, "source differs from the ledger"))
            for key in ("claim_id", "claim_ids", "finding_id", "finding_ids", "assertion_id", "assertion_ids"):
                if key in node:
                    refs = node[key] if isinstance(node[key], list) else [node[key]]
                    if any(not isinstance(r, str) or r not in claims for r in refs):
                        errors.append(at(f"{path}.{key}", "unknown claim reference"))
                    else:
                        if owned is not None and not set(refs) <= owned:
                            errors.append(at(f"{path}.{key}", "claim reference points outside this assertion"))
                        owned = set(refs) if owned is None else owned
                        referenced_claims.update(refs)
                        if "answer" in node and pending & set(refs):
                            errors.append(at(f"{path}.{key}", "answer references a claim with unresolved scientific review"))
            for key in ("evidence", "evidence_id", "evidence_ids"):
                if key in node:
                    items = node[key] if isinstance(node[key], list) else [node[key]]
                    refs = [r.get("id") if isinstance(r, dict) else r for r in items]
                    if any(not isinstance(r, str) or r not in anchors for r in refs):
                        errors.append(at(f"{path}.{key}", "unknown evidence reference"))
                    else:
                        referenced_anchors.update(refs)
                        if owned and not set(refs) <= {ev["id"] for cid in owned for ev in claims[cid]["evidence"]}:
                            errors.append(at(f"{path}.{key}", "evidence belongs to a different claim"))
            if owned and (not isinstance(entry, str) or entry not in claims) and len(owned) == 1 and {"subject", "relation", "object"} & node.keys():
                errors.extend(matching_claim(node, claims[next(iter(owned))], path))
            if "answer" in node and ledger["status"] != "success" and not owned and quantities(str(node["answer"])):
                errors.append(at(f"{path}.answer", "quantified partial answers require verified claim references"))
            errors.extend(answer_consistency(node, owned or eligible, claims, path))
            for key, item in node.items():
                visit(item, f"{path}.{key}", owned)

    visit(result, "$")
    for missing in sorted(referenced_claims - represented_claims):
        errors.append(at("$", f"claim {missing} is referenced but missing from result"))
    for missing in sorted(referenced_anchors - represented_anchors):
        errors.append(at("$", f"evidence {missing} is referenced without an in-result anchor"))
    return errors


def project(ledger, spec, fields=None, custom=None):
    if custom is not None:
        return substitute(custom, ledger)
    keys = set(STANDARD) if spec["allowed"] is None else set(spec["allowed"])
    keys |= set(spec["properties"])
    if spec["allowed"] is None and "verdicts" in ledger:
        keys.add("verdicts")
    output = {}
    for key in sorted(keys):
        normalized = ALIASES.get(key, key)
        if normalized in ledger and normalized != "local_ids":
            output[key] = ledger[normalized]
    if fields:
        if not isinstance(fields, dict):
            raise ValueError("--fields must be a JSON object")
        output.update(substitute(fields, ledger))
    return output
