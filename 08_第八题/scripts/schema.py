"""RAE record schemas and dependency-free validation for local case contracts."""
import json
import re

from primitives import pointer_value

TEXT = {"type": "string", "minLength": 1}
STRING = {"type": "string"}
ID = {"type": "string", "pattern": r"^[A-Za-z][A-Za-z0-9_.-]*$"}
INTEGER = {"type": "integer", "minimum": 0}
BOOL = {"type": "boolean"}
ANY = {}


def choices(*values):
    return {"enum": list(values)}


def array(item, minimum=0, unique=False):
    return {"type": "array", "items": item, "minItems": minimum, "uniqueItems": unique}


def record(optional=None, **fields):
    return {"type": "object", "properties": {**fields, **(optional or {})}, "required": list(fields)}


IDS = array(ID, unique=True)
LINKS = array(ID, 1, unique=True)
NOTES = array(TEXT)
MODES = ("full", "introduction", "related", "position", "edit", "citations", "review")
TRACKS = ("scientific", "argument", "writing")
STATUS = choices("complete", "partial", "failed")
EVIDENCE_TYPES = choices("metadata", "background", "method", "result", "limitation", "dataset", "theory", "draft")

SCHEMAS = {
    "task_spec": record(
        case_id=TEXT, mode=choices(*MODES), task_basis=TEXT,
        sections=array(TEXT, unique=True), language=TEXT, audience=TEXT, style=TEXT,
        citation_style=TEXT, materials=array(TEXT, unique=True), unknowns=NOTES,
        length=record(unit=choices("words", "han", "characters", "none"), minimum=INTEGER,
                      maximum=INTEGER, scope=choices("body", "file")),
        locks=array(record(id=ID, source=TEXT, original=TEXT,
                           replacement=STRING, optional={"pointer": STRING,
                                                         "lines": array(INTEGER, 2)})),
        optional={"status": STATUS, "original_scope": record(source=TEXT, optional={"pointer": STRING,
                                                                             "lines": array(INTEGER, 2)}),
                  "required_headings": array(TEXT, unique=True)}),
    "research_brief": record(
        case_id=TEXT, questions=array(record(id=ID, question=TEXT, stakes=TEXT)),
        statements=array(record(id=ID, question=ID, field=choices(
            "object", "context", "difficulty", "method", "data", "result", "scope", "goal"),
            text=TEXT, scope=TEXT, provenance=choices("target_original", "provided_prior",
                  "public_primary", "secondary", "inference", "unverified"), evidence=IDS))),
    "evidence_ledger": record(
        case_id=TEXT,
        papers=array(record(id=ID, work=ID, path=TEXT, title=TEXT, authors=NOTES,
            year={"type": ["integer", "null"]}, venue=STRING, doi_or_url=STRING,
            version=TEXT, access=choices("full_text", "extract", "abstract", "catalogue"),
            origin=choices("target", "provided_primary", "public_primary", "secondary", "draft"),
            verification=choices("verified", "partial", "unverified"),
            question=STRING, object=STRING, method=STRING, data=STRING, design=STRING,
            baseline=STRING, metrics=NOTES, findings=NOTES, limitations=NOTES, scope=STRING,
            optional={"supersedes": ID, "metadata": ID, "bib": TEXT,
                      "cite_key": TEXT, "citation_forms": NOTES})),
        evidence=array(record(id=ID, paper=ID, claim_supported=TEXT, quote=TEXT,
            location=record(optional={"lines": array(INTEGER, 2), "page": INTEGER,
                                      "pointer": STRING, "extract": TEXT,
                                      "table_or_figure": TEXT, "paragraph_or_row": TEXT},
                            where=TEXT),
            kind=EVIDENCE_TYPES, conditions=NOTES, scope=TEXT,
            confidence=choices("high", "medium", "low"),
            optional={"metric": record(name=TEXT, unit=TEXT, statistical_unit=TEXT, comparator=TEXT)})),
        claims=array(record(id=ID, role=choices("background", "prior", "comparison", "gap", "goal",
            "method", "result", "contribution", "inference", "edit", "review"),
            evidence=LINKS, optional={"values": array(record(anchor=ID, draft=TEXT, source_text=TEXT,
                                                     optional={"group": ANY, "number": ANY})),
                                      "span": TEXT, "reasoning": TEXT}))),
    "comparison_matrix": record(
        case_id=TEXT, question=ID,
        axes=array(record(id=ID, label=TEXT, reason=TEXT)),
        coverage=array(record(paper=ID, decision=choices("include", "auxiliary", "duplicate", "unverified"),
                              reason=TEXT)),
        groups=array(record(id=ID, label=TEXT, axis=ID, shared_question=TEXT, rationale=TEXT,
            papers=LINKS, common=NOTES, differences=NOTES, limits=NOTES,
            cells=array(record(paper=ID, axis=ID, value={"type": ["string", "null"]}, evidence=IDS), 1)))),
    "gap_analysis": record(
        case_id=TEXT, gaps=array(record(id=ID, question=ID, groups=LINKS, closest_prior=LINKS,
            established=NOTES, unresolved_question=TEXT, missing_comparison=TEXT, importance=TEXT,
            support=LINKS, counterevidence=IDS,
            challenges=array(record(paper=ID, test=TEXT, evidence=IDS,
                verdict=choices("supports", "refutes", "limits", "uncertain"), reason=TEXT), 1),
            status=choices("survives", "narrowed", "rejected", "unresolved"), safe_claim=STRING,
            optional={"original_claim": TEXT}))),
    "argument_map": record(
        case_id=TEXT,
        outline=array(record(id=ID, section=choices("introduction", "related", "position"),
            role=choices("background", "problem", "prior", "comparison", "gap", "goal", "method", "contribution"),
            question=ID, purpose=TEXT, links=IDS, claims=IDS)),
        contributions=array(record(id=ID, question=ID, gap=ID, method=LINKS, result=IDS, claims=IDS,
            level=choices("design", "finding", "theorem"), strength=choices("strong", "moderate", "limited"),
            safe_statement=TEXT, excluded_extensions=NOTES))),
    "review_report": record(
        case_id=TEXT, draft_sha256=TEXT,
        reviews=array(record(track=choices(*TRACKS), execution=choices("independent", "separate_pass", "unavailable"),
            reviewer=TEXT, limits=NOTES,
            issues=array(record(id=ID, severity=choices("critical", "major", "minor"), location=TEXT,
                problem=TEXT, evidence=IDS, why=TEXT, suggestion=TEXT,
                disposition=choices("open", "addressed", "accepted_limit"), must_fix=BOOL))), 3)),
    "revision_log": record(
        case_id=TEXT, changes=array(record(id=ID, location=TEXT, before=STRING,
            after=STRING, reason=TEXT, evidence=IDS, review_issues=IDS,
            optional={"supersedes": IDS})),
        uncertainties=array(record(id=ID, affected=TEXT, checked=IDS, missing=TEXT, consequence=TEXT))),
    "delivery": record(
        case_id=TEXT, status=STATUS, result={"type": "object"},
        bindings={"type": "object", "additionalProperties": choices(
            "manuscript", "artifact", "sources", "evidence_ledger", "changes", "uncertainties", "review")},
        optional={"status_pointer": TEXT, "status_values": {"type": "object"}, "artifacts": array(TEXT, unique=True)}),
}


def validate(value, rule, at="$", root=None):
    """Return violations of the documented schema subset. Case-specific unsupported rules are reported separately."""
    root = rule if root is None else root
    if rule is True:
        return []
    if rule is False:
        return [f"{at}: value prohibited"]
    if "$ref" in rule:
        ref = rule["$ref"]
        # A local pointer can describe a shared record. Recursive external resolvers are out of scope.
        if isinstance(ref, str) and ref.startswith("#/"):
            resolved = pointer_value(root, ref[1:])
            if "$ref" not in resolved:
                return validate(value, resolved, at, root)
        return []
    kinds = {"object": dict, "array": list, "string": str, "integer": int,
             "number": (int, float), "boolean": bool, "null": type(None)}
    kind = rule.get("type")
    types = kind if isinstance(kind, list) else [kind]
    if kind and not any(type(value) is kinds.get(t) or (t == "number" and type(value) in (int, float))
                        for t in types):
        return [f"{at}: expected {kind}"]
    errors = []
    if "enum" in rule and not any(type(value) is type(x) and value == x for x in rule["enum"]):
        errors.append(f"{at}: outside allowed values")
    if "const" in rule and (type(value) is not type(rule["const"]) or value != rule["const"]):
        errors.append(f"{at}: differs from required constant")
    for name in ("allOf", "anyOf", "oneOf"):
        if name in rule:
            counts = [not validate(value, option, at, root) for option in rule[name]]
            if not {"allOf": all(counts), "anyOf": any(counts), "oneOf": sum(counts) == 1}[name]:
                errors.append(f"{at}: {name} failed")
    if "not" in rule and not validate(value, rule["not"], at, root):
        errors.append(f"{at}: disallowed by not")
    if isinstance(value, dict):
        properties = rule.get("properties", {})
        errors.extend(f"{at}: missing {key}" for key in rule.get("required", []) if key not in value)
        for key, child in value.items():
            subrule = properties.get(key, rule.get("additionalProperties", True))
            errors.extend(validate(child, subrule, f"{at}.{key}", root))
    elif isinstance(value, list):
        if len(value) < rule.get("minItems", 0) or len(value) > rule.get("maxItems", len(value)):
            errors.append(f"{at}: item count out of bounds")
        if rule.get("uniqueItems") and len({json.dumps(x, sort_keys=True) for x in value}) != len(value):
            errors.append(f"{at}: duplicate array entries")
        items = rule.get("items", True)
        if isinstance(items, (dict, bool)):
            for index, child in enumerate(value):
                errors.extend(validate(child, items, f"{at}[{index}]", root))
    elif isinstance(value, str):
        if len(value) < rule.get("minLength", 0) or len(value) > rule.get("maxLength", len(value)):
            errors.append(f"{at}: string length out of bounds")
        if rule.get("pattern") and not re.search(rule["pattern"], value):
            errors.append(f"{at}: pattern mismatch")
    elif type(value) in (int, float):
        if value < rule.get("minimum", value) or value > rule.get("maximum", value):
            errors.append(f"{at}: number out of bounds")
    return errors


def contract_validate(contract, result):
    if isinstance(contract, dict):
        errors = validate(result, contract, "result")
        fields = contract.get("required_fields", [])
    elif isinstance(contract, list):
        errors, fields = [], contract
    else:
        return [], ["Read the original prose contract and verify the deliverable manually."]
    for field in fields:
        key = field.get("name") if isinstance(field, dict) else field
        if isinstance(key, str) and key not in result:
            errors.append(f"result: missing {key}")
    supported = {"type", "enum", "const", "required", "properties", "additionalProperties", "items", "minItems",
                 "maxItems", "uniqueItems", "minLength", "maxLength", "minimum", "maximum", "pattern",
                 "allOf", "anyOf", "oneOf", "not", "description", "title", "default", "$schema", "$defs",
                 "definitions", "examples", "$ref", "required_fields"}

    def unsupported(rule):
        if not isinstance(rule, dict):
            return set()
        found = set(rule) - supported
        if "$ref" in rule:
            found.add("review recursive or external $ref")
        if isinstance(rule.get("items"), list):
            found.add("tuple items")
        for key in ("properties", "definitions", "$defs"):
            for child in rule.get(key, {}).values():
                found.update(unsupported(child))
        for key in ("items", "additionalProperties", "not"):
            found.update(unsupported(rule.get(key)))
        for key in ("oneOf", "anyOf", "allOf"):
            for child in rule.get(key, []):
                found.update(unsupported(child))
        return found

    notes = unsupported(contract)
    return errors, ["Manually verify contract: " + ", ".join(sorted(notes))] if notes else []
