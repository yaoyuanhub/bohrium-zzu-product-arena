"""Validate evidence-bearing annotations and compile the directed graph."""
import re
from collections import Counter
from itertools import combinations

from common import Invalid, nonempty, unique_quote, valid_id

KINDS = set("method material task metric finding researcher sample model dataset condition quantity other".split())
STATES = {"success", "partial"}
VOICES = {"own", "cited", "hypothesis"}
POLARITIES = {"affirmed", "negated", "uncertain"}
DECISIONS = {"merge", "distinct", "unresolved"}
CONFLICT_KINDS = {"contradiction", "condition_difference", "homonym", "unresolved"}
SUBJECTS = "task method model material sample dataset finding other"
TARGETS = "task method model material sample dataset condition metric finding other"

RULES = {
    "uses": (SUBJECTS, "method material model sample dataset metric other"),
    "applies_to": ("method model material task", "task sample dataset material condition other"),
    "measures": ("method task model metric", "metric finding quantity condition other"),
    "evaluated_on": ("method model task", "dataset sample material condition task other"),
    "compared_with": (TARGETS, TARGETS),
    "outperforms": ("method model material", "method model material"),
    "supports": (TARGETS + " quantity", "finding task method model other"),
    "contradicts": (TARGETS + " quantity", "finding method model other"),
    "reports": (SUBJECTS + " researcher", "quantity finding metric condition other"),
    "associated_with": (TARGETS + " quantity researcher", TARGETS + " quantity researcher"),
    "has_value": ("metric", "quantity"),
    "under_condition": (TARGETS + " quantity", "condition"),
    "defined_as": (TARGETS, TARGETS),
    "authored_by": (TARGETS, "researcher"),
    "part_of": (TARGETS + " quantity researcher", TARGETS + " quantity researcher"),
}


class Diagnostics:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, field, reason, object_id=None, source_id=None, paragraph_id=None):
        self.errors.append(self.record(field, reason, object_id, source_id, paragraph_id))

    def warn(self, field, reason, object_id=None, source_id=None, paragraph_id=None):
        self.warnings.append(self.record(field, reason, object_id, source_id, paragraph_id))

    @staticmethod
    def record(field, reason, object_id, source_id, paragraph_id):
        return {"field": field, "reason": str(reason), "object_id": object_id,
                "source_id": source_id, "paragraph_id": paragraph_id}


def require(test, message):
    if not test:
        raise Invalid(message)


def source_set(evidence):
    return {entry["source_id"] for entry in evidence}


def qualifier_values(value):
    if isinstance(value, dict):
        for field, child in value.items():
            require(nonempty(field), "qualifier names must be nonempty")
            yield from qualifier_values(child)
    elif isinstance(value, list):
        require(bool(value), "qualifier arrays may not be empty")
        for child in value:
            yield from qualifier_values(child)
    else:
        require(nonempty(value), "each qualifier value must be a string copied from the source")
        yield value


def semantic_row(name, row):
    if name == "node":
        keys = ("id", "label", "kind", "member_ids", "aliases", "evidence")
        return {**{key: row.get(key) for key in keys},
                "scope": "instance" if row.get("scope") == "study_specific" else row.get("scope")}
    keys = ("from", "to", "local_from", "local_to", "relation", "voice", "polarity", "qualifiers", "evidence")
    return {**{key: row.get(key) for key in keys},
            "evidence_strength": row.get("evidence_strength", "direct" if row.get("voice") == "own" else "indirect")}


def evidence_for(values, index, diagnostics, label, field, object_id, optional=False):
    if not isinstance(values, list) or (not values and not optional):
        diagnostics.error(field, "provide evidence as a nonempty array", object_id)
        return []
    resolved = []
    for number, entry in enumerate(values):
        location = f"{field}/{number}"
        declared = entry if isinstance(entry, dict) else {}
        if declared:
            entry = [declared.get(key) for key in ("source_id", "paragraph_id", "quote")]
            if "surface" in declared:
                entry.append(declared["surface"])
        source = entry[0] if isinstance(entry, list) and entry and isinstance(entry[0], str) else None
        pid = entry[1] if isinstance(entry, list) and len(entry) > 1 and isinstance(entry[1], str) else None
        try:
            require(isinstance(entry, list) and len(entry) in {3, 4} and source and pid,
                    "use [source_id, paragraph_id, quote, optional surface]")
            require(len(entry) == 3 or label is not None, "surface is reserved for nodes")
            paragraph = index.get((source, pid))
            require(paragraph is not None, "paragraph is unavailable in this source")
            raw = paragraph["text"]
            begin, end = unique_quote(raw, entry[2])
            quote = raw[begin:end]
            item = {"source_id": source, "paragraph_id": pid, "quote": quote,
                    "start": begin, "end": end, "file": paragraph["file"],
                    "locator": paragraph["locator"], "origin": paragraph["origin"]}
            for key in ("file", "start", "end", "locator"):
                if key in declared:
                    require(type(declared[key]) is type(item[key]) and declared[key] == item[key],
                            f"supplied {key} disagrees with the indexed quote")
            if label is not None:
                surface = entry[3] if len(entry) == 4 else label
                require(nonempty(surface) and surface in quote, "copy the node surface from the raw quote")
                item["surface"] = surface
            if len(quote) > 500:
                diagnostics.warn(location, "consider a shorter unambiguous quote", object_id, source, pid)
            if isinstance(values[number], dict) and (len(quote.strip()) < 3 or label is None and len(quote.strip()) < 12):
                diagnostics.warn(location, "short quote needs context to identify the claim", object_id, source, pid)
            if item not in resolved:
                resolved.append(item)
        except (Invalid, TypeError) as error:
            diagnostics.error(location, error, object_id, source, pid)
    return resolved


def records(draft, key, diagnostics, with_id=True):
    items = draft.get(key, [])
    if not isinstance(items, list):
        diagnostics.error(key, "expected an array")
        return
    used = set()
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            diagnostics.error(f"{key}/{i}", "expected an object")
            continue
        object_id = item.get("id")
        if (with_id or "id" in item) and (not valid_id(object_id) or object_id in used):
            diagnostics.error(f"{key}/{i}/id", "ID is invalid or duplicated", object_id)
            continue
        if object_id:
            used.add(object_id)
        yield i, item


def relation_rules(draft, diagnostics, allowed=KINDS):
    rules = {name: {"from_kinds": kinds[0].split(), "to_kinds": kinds[1].split()}
             for name, kinds in RULES.items()}
    extra = draft.get("relation_defs", {})
    if not isinstance(extra, dict):
        diagnostics.error("relation_defs", "expected an object")
        return rules
    for name, definition in extra.items():
        try:
            require(valid_id(name) and name not in rules, "custom relation name is invalid or already defined")
            require(isinstance(definition, dict) and nonempty(definition.get("meaning")),
                    "provide a relation meaning")
            for key in ("from_kinds", "to_kinds"):
                kinds = definition.get(key)
                require(isinstance(kinds, list) and kinds and all(isinstance(kind, str) and kind in allowed
                                                                 for kind in kinds), f"invalid {key}")
            rules[name] = definition
        except Invalid as error:
            diagnostics.error(f"relation_defs/{name}", error, name)
    return rules


def compile_graph(draft, index, diagnostics, previous=None, modern=False, node_types=KINDS, summaries=False):
    require(isinstance(draft, dict), "candidate must be an object")
    case_id = index["case_id"]
    status = draft.get("status")
    if draft.get("case_id") != case_id:
        diagnostics.error("case_id", "candidate does not match the indexed case")
    if status not in STATES:
        diagnostics.error("status", "use success or partial for the candidate")
    sources = index["sources"]
    if draft.get("sources") is not None:
        declarations = draft["sources"]
        if not isinstance(declarations, dict) or set(declarations) != set(sources):
            diagnostics.error("sources", "source declarations must cover the indexed articles")
        else:
            for key, declared in declarations.items():
                expected = sources[key]
                if isinstance(declared, str):
                    declared = {"status": declared}
                if not isinstance(declared, dict) or any(expected.get(field) != value
                                                         for field, value in declared.items()):
                    diagnostics.error(f"sources/{key}", "source declaration differs from the index", key)
    if status == "success" and index["incomplete"]:
        diagnostics.error("status", "intake is incomplete; publish an honest partial result")
    for item in index["errors"] + index["warnings"]:
        diagnostics.warn("sources", item["detail"], source_id=item.get("source_id"))

    positions = {(row["source_id"], row["paragraph_id"]): row for row in index["paragraphs"]}
    nodes = {}
    for i, item in records(draft, "nodes", diagnostics):
        object_id = item["id"]
        try:
            label, kind, scope = item.get("label"), item.get("kind"), item.get("scope")
            require(nonempty(label) and kind in node_types and scope in {"concept", "instance"},
                    "provide label, known kind and concept or instance scope")
            refs = evidence_for(item.get("evidence"), positions, diagnostics, label, f"nodes/{i}/evidence", object_id)
            supported_sources = source_set(refs)
            require(len(supported_sources) == 1, "a local node must be grounded in exactly one article")
            source = next(iter(supported_sources))
            prefix = re.sub(r"[^A-Za-z0-9_.:-]", "-", source).lstrip("._:-")
            require(modern or (prefix and object_id.lower().startswith(prefix.lower()) and len(object_id) > len(prefix)
                    and object_id[len(prefix)] in "-._:"), "local node ID must start with its source prefix and a separator")
            names = item.get("aliases", [])
            require(isinstance(names, list) and all(nonempty(name) and
                                                    any(name in ref["quote"] for ref in refs) for name in names),
                    "aliases must occur in the node's evidence")
            nodes[object_id] = {**item, "aliases": sorted(set(names + [ref["surface"] for ref in refs])),
                                "source_id": source, "evidence": refs}
        except (Invalid, TypeError) as error:
            diagnostics.error(f"nodes/{i}", error, object_id)

    rules = relation_rules(draft, diagnostics, node_types)
    edges = {}
    for i, item in records(draft, "edges", diagnostics):
        object_id = item["id"]
        try:
            start, end = nodes.get(item.get("from")), nodes.get(item.get("to"))
            require(start and end, "edge endpoints must be valid local node IDs")
            source = start["source_id"]
            require(source == end["source_id"], "edge endpoints must come from the same article")
            rule = rules.get(item.get("relation"))
            require(rule and start["kind"] in rule["from_kinds"] and end["kind"] in rule["to_kinds"],
                    "relation direction or endpoint kinds violate its definition")
            require(item.get("voice") in VOICES and item.get("polarity") in POLARITIES,
                    "use a known voice and polarity")
            refs = evidence_for(item.get("evidence"), positions, diagnostics, None, f"edges/{i}/evidence", object_id)
            require(source_set(refs) == {source}, "edge evidence must come from its endpoint article")
            qualifiers = item.get("qualifiers", {})
            require(isinstance(qualifiers, dict), "qualifiers must be an object")
            if not summaries or not item.get("_descriptive_condition"):
                for value in qualifier_values(qualifiers):
                    require(any(value in ref["quote"] for ref in refs), f"qualifier has no verbatim evidence: {value!r}")
            edges[object_id] = {**item, "source_id": source, "evidence": refs, "qualifiers": qualifiers,
                                "local_from": start["id"], "local_to": end["id"]}
            if summaries:
                edges[object_id].pop("_descriptive_condition", None)
        except (Invalid, TypeError) as error:
            diagnostics.error(f"edges/{i}", error, object_id)

    alignments, pairs = [], set()
    for i, item in records(draft, "alignments", diagnostics, False):
        left, right = item.get("left"), item.get("right")
        label = item.get("id") or f"{left}/{right}"
        try:
            canonical = summaries and item.get("_canonical_alignment") and item.get("scope") == "within_paper"
            require(left in nodes and right in nodes and (left != right or canonical),
                    "alignment needs two local nodes or a verified within-paper canonical node")
            pair = frozenset((left, right))
            require(pair not in pairs, "duplicate alignment pair")
            pairs.add(pair)
            decision = item.get("decision")
            require(decision in DECISIONS and nonempty(item.get("reason")), "provide decision and reason")
            refs = evidence_for(item.get("evidence"), positions, diagnostics, None,
                                f"alignments/{i}/evidence", label)
            endpoints = [nodes[left], nodes[right]]
            def supports_node(node):
                return any(ref["source_id"] == node["source_id"]
                           and any(name in ref["quote"] for name in node["aliases"]) for ref in refs)
            require(source_set(refs) == {node["source_id"] for node in endpoints}
                    and all(supports_node(node) for node in endpoints),
                    "alignment evidence must name both local concepts or instances")
            if decision == "merge":
                require(endpoints[0]["kind"] == endpoints[1]["kind"]
                        and endpoints[0]["scope"] == endpoints[1]["scope"], "merge requires the same kind and scope")
                if endpoints[0]["scope"] == "instance" and len(source_set(refs)) > 1:
                    identity = item.get("identity", {})
                    require(isinstance(identity, dict), "instance identity must be an object")
                    for field in ("identifier", "version"):
                        token = identity.get(field)
                        require(nonempty(token), f"cross-article instance merge needs {field}")
                        exact = re.compile(r"(?<![\w.:-])" + re.escape(token) + r"(?![\w:-]|\.\w)")
                        require({ref["source_id"] for ref in refs if exact.search(ref["quote"])} == source_set(refs),
                                f"both originals must contain the complete {field}")
            alignments.append({**item, "evidence": refs})
            if summaries:
                alignments[-1].pop("_implicit", None)
                alignments[-1].pop("_canonical_alignment", None)
        except (Invalid, TypeError) as error:
            diagnostics.error(f"alignments/{i}", error, label)

    parent = {key: key for key in nodes}

    def representative(node):
        while node != parent[node]:
            node = parent[node]
        return node

    for item in alignments:
        if item["decision"] == "merge":
            left, right = sorted(representative(item[key]) for key in ("left", "right"))
            parent[right] = left
    groups = {}
    for member in nodes:
        groups.setdefault(representative(member), []).append(member)
    decisions = {frozenset((item["left"], item["right"])): item
                 for item in alignments}
    for item in alignments:
        if item["decision"] != "merge" and representative(item["left"]) == representative(item["right"]):
            diagnostics.error("alignments", "transitive merge contradicts a distinct or unresolved decision",
                              item.get("id") or f'{item["left"]}/{item["right"]}')
    for members in groups.values():
        for left, right in combinations(members, 2):
            if nodes[left]["scope"] == "instance" and nodes[left]["source_id"] != nodes[right]["source_id"]:
                decision = decisions.get(frozenset((left, right)), {})
                if decision.get("decision") != "merge" or "identity" not in decision:
                    diagnostics.error("alignments", "cross-article instance groups require pairwise identity",
                                      f"{left}/{right}")

    prior = previous or {}
    old_nodes = {node["id"]: node for node in prior.get("nodes", [])}
    canon, aliases = {}, {}
    for _, members in sorted(groups.items()):
        members = sorted(members)
        prior_ids = [key for key in members if key in old_nodes]
        preferred = [key for key in members if key in draft.get("_public_node_ids", [])] if modern else []
        winner = (prior_ids or preferred or members)[0]
        local = nodes[winner]
        refs = [ref for key in members for ref in nodes[key]["evidence"]]
        row = {"id": winner, "label": local["label"], "kind": local["kind"], "scope": local["scope"],
               "member_ids": members, "members": [nodes[key] for key in members],
               "source_ids": sorted(source_set(refs)), "evidence": refs,
               "aliases": sorted({name for key in members for name in [nodes[key]["label"], *nodes[key]["aliases"]]})}
        canon[winner] = row
        aliases.update(dict.fromkeys(members, winner))
    for edge in edges.values():
        edge.update({"from": aliases[edge["local_from"]], "to": aliases[edge["local_to"]]})

    conflicts = []
    for i, item in records(draft, "conflicts", diagnostics):
        object_id = item["id"]
        try:
            require(item.get("kind") in CONFLICT_KINDS and
                    item.get("status") in {"unresolved", "resolved_by_source_scope"} and nonempty(item.get("detail")),
                    "provide conflict kind, status and detail")
            node_ids, edge_ids = item.get("node_ids", []), item.get("edge_ids", [])
            require(isinstance(node_ids, list) and isinstance(edge_ids, list) and (node_ids or edge_ids)
                    and all(key in nodes for key in node_ids) and all(key in edges for key in edge_ids),
                    "conflict must refer to existing nodes or edges")
            refs = evidence_for(item.get("evidence"), positions, diagnostics, None,
                                f"conflicts/{i}/evidence", object_id)
            related_sources = {nodes[key]["source_id"] for key in node_ids} | {edges[key]["source_id"] for key in edge_ids}
            require(related_sources == source_set(refs), "conflict evidence must cover every related source")
            if item["kind"] in {"contradiction", "condition_difference"}:
                require(len(set(edge_ids)) >= 2, "comparison conflicts need two actual edges")
            conflicts.append({**item, "local_node_ids": node_ids, "node_ids": sorted({aliases[key] for key in node_ids}),
                              "edge_ids": edge_ids, "evidence": refs})
        except (Invalid, TypeError) as error:
            diagnostics.error(f"conflicts/{i}", error, object_id)

    issues = []
    missing_categories = {"missing_material", "parse_failure", "unavailable", "unknown", "not_reported",
                          "missing_paragraphs", "missing_manifest", "budget", "hash_mismatch"}
    for i, item in records(draft, "issues", diagnostics, False):
        try:
            require(all(nonempty(item.get(key)) for key in ("category", "detail", "next_step")),
                    "issue needs category, detail and next_step")
            optional = item["category"] in missing_categories
            refs = evidence_for(item.get("evidence", []), positions, diagnostics, None,
                                f"issues/{i}/evidence", item.get("id"), optional)
            issues.append({**item, "evidence": refs})
        except Invalid as error:
            diagnostics.error(f"issues/{i}", error, item.get("id"))
    for item in index["errors"]:
        issues.append({**item, "evidence": [], "next_step": "Inspect the named input and rebuild its index."})
    for limitation in index["unavailable_content"]:
        issues.append({"category": "unavailable", "detail": limitation, "evidence": [],
                       "next_step": "Use original inline content or request the linked attachment."})
    if status == "partial" and not issues:
        diagnostics.error("issues", "a partial candidate must describe its specific missing work")

    changes = []
    old_edges = {edge["id"]: edge for edge in prior.get("edges", [])}
    ids = set(nodes) | set(edges) | set(old_nodes) | set(old_edges)
    for i, item in records(draft, "changes", diagnostics, False):
        try:
            targets = item.get("target_ids", [])
            require(nonempty(item.get("action")) and nonempty(item.get("details")) and
                    isinstance(targets, list) and all(key in ids for key in targets),
                    "change needs action, details and valid target_ids")
            changes.append(item)
        except (Invalid, TypeError) as error:
            diagnostics.error(f"changes/{i}", error, item.get("id"))
    if previous is None:
        changes.insert(0, {"action": "initial", "details": "Compiled the first evidence graph.",
                           "target_ids": sorted(canon)})
    else:
        require(previous.get("case_id") == case_id, "previous graph is from a different case")
        delta = {}
        for name, old, new in (("node", old_nodes, canon), ("edge", old_edges, edges)):
            delta[f"retained_{name}_ids"] = sorted(old.keys() & new.keys())
            delta[f"added_{name}_ids"] = sorted(new.keys() - old.keys())
            delta[f"removed_{name}_ids"] = sorted(old.keys() - new.keys())
            changed = sorted(key for key in old.keys() & new.keys() if
                             (semantic_row(name, old[key]) != semantic_row(name, new[key])
                              if modern else old[key] != new[key]))
            delta[f"changed_{name}_ids"] = changed
            if changed and not all(any(key in item.get("target_ids", []) for item in changes) for key in changed):
                diagnostics.warn("changes", f"Retained {name} IDs with changed content need an author explanation.")
        if previous.get("sources") != sources or previous.get("input_files") != index["files"]:
            delta["source_fingerprints_changed"] = True
        changes.insert(0, {"action": "revision", "details": "Compared verified graph IDs and source fingerprints.",
                           "target_ids": [], **delta})
    covered = Counter(edge["source_id"] for edge in edges.values())
    supported = sorted(covered)
    if status == "success" and (len(supported) < 2 or set(index["source_ids"]) != set(supported)):
        diagnostics.error("sources", "success requires meaningful edges from every registered article and at least two")
    if modern:
        usable = {source for source, info in sources.items() if info["paragraph_count"]}
        if not usable or not usable <= covered.keys():
            diagnostics.error("sources", "verified graphs require a substantive relation from each usable source")
    if status == "partial":
        for source in sources.keys() - covered.keys():
            diagnostics.warn("sources", "no verified relation is present in this draft", source_id=source)
    return {"case_id": case_id, "status": status, "sources": sources, "relation_defs": rules,
            "nodes": [canon[key] for key in sorted(canon)], "edges": [edges[key] for key in sorted(edges)],
            "alignments": [{**item, "left_canonical": aliases[item["left"]],
                            "right_canonical": aliases[item["right"]]} for item in alignments],
            "conflicts": conflicts, "issues": issues, "changes": changes,
            "coverage": {"source_ids": supported, "edge_counts": dict(covered)},
            "input_files": index["files"]}
