"""Conservative aliases and stage defaults for case-owned result contracts."""
from case_output import contradicts_completion, is_partial, schema_contract
from study_views import CANONICAL_SLOTS


ALIASES = {
    "card": "paper_card", "article_card": "paper_card", "paper_profile": "paper_card",
    "sections": "section_notes", "section_summaries": "section_notes", "outline_notes": "section_notes",
    "concepts": "knowledge_points", "key_concepts": "knowledge_points", "knowledge_items": "knowledge_points",
    "evidence": "sources", "source_refs": "sources", "references_used": "sources", "citations": "sources",
    "bibliography": "citation_metadata", "metadata": "citation_metadata", "bibliographic_metadata": "citation_metadata",
    "reader_answers": "answers", "responses": "answers", "qa": "answers",
    "study_limitations": "limitations", "limitations_and_scope": "limitations",
    "uncertainties": "uncertainty", "open_issues": "uncertainty", "unresolved_items": "uncertainty",
    "run_status": "status", "completion_status": "status", "state": "status",
    "change_log": "changes", "changelog": "changes", "revision_log": "changes",
}
KINDS = {"object": dict, "array": list, "string": str, "boolean": bool,
         "number": (int, float), "integer": int, "null": type(None)}
SCIENCE_ALIASES = {
    "main_findings": "key_findings", "findings": "key_findings",
    "study_question": "research_question", "data_summary": "data_and_materials",
    "methods": "methodology_and_conditions", "assumptions": "premises_and_assumptions",
}


def resolve_rule(contract, rule):
    seen = set()
    while isinstance(rule, dict) and isinstance(rule.get("$ref"), str):
        ref = rule["$ref"]
        if not ref.startswith("#/") or ref in seen:
            break
        seen.add(ref)
        target = contract
        for part in ref[2:].split("/"):
            if not isinstance(target, dict):
                return rule
            target = target.get(part.replace("~1", "/").replace("~0", "~"))
        if not isinstance(target, dict):
            return rule
        rule = dict(target, **{k: v for k, v in rule.items() if k != "$ref"})
    return rule


def field_rule(contract, key):
    if not isinstance(contract, dict):
        return None
    if not schema_contract(contract):
        return contract.get(key)
    seen = set()

    def find(node):
        if not isinstance(node, dict) or id(node) in seen:
            return None
        seen.add(id(node))
        prop = node.get("properties", {}).get(key)
        if prop is not None:
            return resolve_rule(contract, prop)
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/"):
            target = contract
            for part in ref[2:].split("/"):
                target = target.get(part.replace("~1", "/").replace("~0", "~"), {})
            return find(target)
        for child in node.get("allOf", []):
            rule = find(child)
            if rule is not None:
                return rule
        return None

    return find(contract)


def shape(value, rule, contract=None):
    rule = resolve_rule(contract, rule) if contract is not None else rule
    if not isinstance(rule, dict):
        return value
    if isinstance(value, list) and isinstance(rule.get("items"), dict):
        return [shape(item, rule["items"], contract) for item in value]
    if not isinstance(value, dict):
        return value
    fields = rule.get("properties", {})
    return {key: shape(item, fields.get(key), contract) for key, item in value.items()
            if key in fields or rule.get("additionalProperties") is not False}


def typed_science(slot, rule, contract, checkpoint):
    rule = resolve_rule(contract, rule)
    kind = rule.get("type") if isinstance(rule, dict) else rule
    if isinstance(kind, list):
        if checkpoint and "null" in kind:
            return None
        kind = next((item for item in kind if item in {"string", "object", "array"}), None)
    statements = slot.get("statements", [])
    if kind == "string":
        return " ".join(item["text"] for item in statements)
    if kind == "array":
        items = resolve_rule(contract, rule.get("items", {})) if isinstance(rule, dict) else {}
        if isinstance(items, dict) and items.get("type") == "string":
            return [item["text"] for item in statements]
        return [shape(item, items, contract) for item in statements]
    if kind == "object":
        props = rule.get("properties", {}) if isinstance(rule, dict) else {}
        values = dict(slot)
        values["statements"] = typed_science(slot, props.get("statements", "array"), contract, checkpoint)
        values["text"] = typed_science(slot, "string", contract, checkpoint)
        values["items"] = typed_science(slot, props.get("items", "array"), contract, checkpoint)
        if checkpoint:
            values.update(status="pending", scope="", claims=[], sources=[], locators=[], verification="pending")
        if props:
            return shape({key: values[key] for key in props if key in values}, rule, contract)
        return slot
    if kind == "null" and not statements:
        return None
    return statements


def stage_status(rule, complete):
    fallback = "success" if complete else "partial"
    declared = rule.get("enum", [rule["const"]] if "const" in rule else []) if isinstance(rule, dict) else []
    words = {fallback, "complete", "completed", "ok", "成功", "已完成", "完成"}
    if isinstance(rule, dict) and rule.get("type") == "object":
        result = {}
        for key, child in rule.get("properties", {}).items():
            if key in {"status", "state", "code"}:
                result[key] = stage_status(child, complete)
            elif key in {"ok", "success", "completed"} and isinstance(child, dict) and child.get("type") == "boolean":
                result[key] = complete
        return result
    if complete:
        eligible = [value for value in declared if isinstance(value, str) and
                    value.casefold() in words and not contradicts_completion(value)]
    else:
        eligible = [value for value in declared if is_partial(value)]
    return fallback if fallback in eligible or not eligible else eligible[0]


def project_defaults(defaults, contract, wanted, complete, checkpoint):
    result = {}
    card_placeholders = {"title": "", "identity": {}, "fields": {}, "term_index": {}, "questions": [],
                         "standard_fields": {}, "canonical_fields": {}}
    card = defaults.get("paper_card", {})
    for key in sorted(wanted):
        rule = field_rule(contract, key)
        science = SCIENCE_ALIASES.get(key, key)
        if science in CANONICAL_SLOTS:
            result[key] = typed_science(card.get("canonical_fields", {}).get(science, {}),
                                        rule, contract, checkpoint)
            continue
        if key in {"title", "paper_title", "article_title", "abstract", "paper_abstract"}:
            value = (card.get("title", "") if "title" in key else
                     defaults.get("__abstract") or card.get("identity", {}).get("abstract", ""))
            result[key] = value
            continue
        canonical = key if key in defaults else ALIASES.get(key)
        if key == "status" or canonical == "status":
            result[key] = stage_status(rule, complete)
            continue
        if canonical not in defaults:
            continue
        value = defaults[canonical]
        if key in ALIASES:
            kind = rule.get("type") if isinstance(rule, dict) else rule
            choices = kind if isinstance(kind, list) else [kind]
            explicit = [KINDS[kind_] for kind_ in choices if isinstance(kind_, str) and kind_ in KINDS]
            if explicit and not any(isinstance(value, kind_) for kind_ in explicit):
                continue
        if checkpoint and canonical == "paper_card" and isinstance(rule, dict):
            value = {name: card_placeholders[name] for name in rule.get("required", []) if name in card_placeholders}
        if checkpoint and canonical == "citation_metadata" and isinstance(rule, dict):
            recognized = {"title": "", "authors": [], "year": None, "doi": "", "version": ""}
            value = {name: recognized[name] for name in rule.get("required", []) if name in recognized}
        result[key] = shape(value, rule, contract)
    return result


def aliases_for(fields, canonical):
    return [key for key in fields if ALIASES.get(key, key) == canonical]


def bindings_view(fields):
    result = dict(fields)
    for field, canonical in ALIASES.items():
        if field in fields:
            result.setdefault(canonical, fields[field])
    return result


def audit_fields(contract, wanted, fields, complete, accepted, errors):
    """Describe actual leaf values without manufacturing content for unknown keys."""
    rows = []
    optional_empty = {"concepts", "knowledge_points", "term_index", "knowledge_items", "key_concepts",
                      "sources", "evidence", "citations", "references_used", "source_refs", "limitations",
                      "study_limitations", "uncertainty", "uncertainties", "open_issues", "changes",
                      "change_log", "revision_log", "changelog", "limitations_and_scope", "unresolved_items"}
    def path_text(path):
        return "result" + "".join("[%d]" % part if isinstance(part, int) else "." + part for part in path)

    def walk(value, path, rule, present):
        rule = resolve_rule(contract, rule)
        name = path_text(path)
        empty = present and (value is None or value == "" or value == [] or value == {})
        disposition = "substantive" if present else "not_configured"
        if empty:
            permitted = path[-1] in optional_empty or accepted.get(name[7:]) or accepted.get(path[-1])
            if value is None and isinstance(rule, dict):
                permitted = permitted or rule.get("type") == "null" or "null" in (rule.get("type") or ()) or None in rule.get("enum", [])
            disposition = "empty_allowed" if complete and permitted else "not_finished"
        rows.append({"path": name, "disposition": disposition, "provided": present})
        if not present or empty or not isinstance(rule, dict):
            return
        if isinstance(value, list) and isinstance(rule.get("items"), dict):
            for i, item in enumerate(value):
                walk(item, [*path, i], rule["items"], True)
        if isinstance(value, dict):
            props = rule.get("properties", {})
            for child in sorted(set(props) | set(rule.get("required", []))):
                walk(value.get(child), [*path, child], props.get(child), child in value)

    for key in sorted(wanted | fields.keys()):
        walk(fields.get(key), [key], field_rule(contract, key), key in fields)
    return {"stage": "complete" if complete else "partial", "fields": rows, "errors": errors}
