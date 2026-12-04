"""Validate and export the default public candidate without rewriting its claims."""
import json
import re
import sys
import xml.etree.ElementTree as ET
from itertools import chain
from pathlib import Path

from basic_query import CLAIMS, Queries, validate as validate_query
from common import Invalid, atomic_write, nonempty, read_json, valid_id, write_json
from graph import require
from intake import doi_value

FIELDS = ("papers", "nodes", "edges", "alignments", "conflicts", "uncertainties", "changes", "queries")
AVAILABILITY = {"available", "partial", "missing", "unreadable"}
CONFLICTS = {"contradiction", "condition_difference", "homonym", "unresolved"}
ACTIONS = {"initial_build", "retained", "added", "removed", "merged", "kept_separate", "conflict_recorded"}
GRAPHML_FIELDS = {
    "node": {"label": "label", "type": "type", "scope": "scope", "evidence": "evidence_json"},
    "edge": {"predicate": "predicate", "conditions": "conditions", "claim_mode": "claim_mode",
             "evidence": "evidence_json"},
}


def ids_exist(record, attr, available, optional=True):
    if optional and attr not in record:
        return []
    ids = record.get(attr)
    require(isinstance(ids, list) and all(valid_id(item) and item in available for item in ids),
            f"{attr} must refer to existing graph objects")
    return ids


def checked_evidence(item, paragraphs, warnings, location):
    evidence = item.get("evidence")
    require(isinstance(evidence, list) and evidence, "no evidence")
    result = set()
    for ref in evidence:
        require(isinstance(ref, dict) and all(nonempty(ref.get(key)) for key in ("source_id", "paragraph_id", "quote")),
                "evidence needs source_id, paragraph_id and quote")
        source, paragraph_id = ref["source_id"], ref["paragraph_id"]
        contents = paragraphs.get((source, paragraph_id))
        require(contents is not None, f"{source}/{paragraph_id}: source paragraph not indexed")
        quote = " ".join(ref["quote"].split())
        require(quote in contents, f"{source}/{paragraph_id}: quote is not a contiguous original passage")
        if not 8 <= len(quote) <= 500:
            warnings.append(f"{location}, {source}/{paragraph_id}: review short or long original quote")
        result.add(source)
    return result


def distinct_records(rows, field, errors):
    seen = set()
    for i, item in enumerate(rows):
        if not isinstance(item, dict):
            errors.append(f"{field}[{i}]: expected an object")
            continue
        ident = item.get("id")
        if not valid_id(ident) or ident in seen:
            errors.append(f"{field}[{i}]: missing, invalid or duplicate ID {ident!r}")
            continue
        seen.add(ident)
        yield ident, item


def verify(draft, index):
    errors = list(index.get("errors", []))
    warnings = list(index.get("warnings", []))
    reads = {row["source_id"] for row in index["paragraphs"]}
    observed = set()
    if errors:
        return errors, warnings, observed
    require(isinstance(draft, dict), "candidate must be a JSON object")
    if not nonempty(draft.get("case_id")) or not nonempty(draft.get("status")):
        errors.append("candidate requires nonempty case_id and status")
        return errors, warnings, observed
    if index["incomplete"] and draft["status"] == "success":
        errors.append("success is invalid for an incomplete material index")
        return errors, warnings, observed
    for field in FIELDS:
        if not isinstance(draft.get(field), list):
            errors.append(f"{field}: expected an array")
    if errors:
        return errors, warnings, observed

    paragraphs = {(row["source_id"], row["paragraph_id"]): " ".join(row["text"].split())
                  for row in index["paragraphs"]}
    declared, dois, nodes, edges = set(), set(), {}, {}
    node_sources = {}
    if index["incomplete"]:
        warnings.append("This candidate uses an incomplete material index; report the missing source")
    for i, paper in enumerate(draft["papers"]):
        try:
            require(isinstance(paper, dict), "expected a paper record")
            source = paper.get("source_id")
            require(nonempty(source) and source not in declared, "missing or duplicate paper source_id")
            declared.add(source)
            doi = doi_value(paper.get("doi"))
            if doi:
                require(doi not in dois, f"duplicate DOI {doi} is not an independent second paper")
                dois.add(doi)
            availability = paper.get("availability", "available")
            require(availability in AVAILABILITY, "invalid paper availability")
            if availability == "available":
                require(source in reads, f"available paper {source!r} has no indexed text")
            else:
                require(draft["status"] != "success", "success requires each registered paper to be available")
                warnings.append(f"{source}: paper availability is {availability}")
        except (Invalid, TypeError) as error:
            errors.append(f"papers[{i}]: {error}")
    if reads - declared:
        errors.append(f"Missing paper registration for {', '.join(sorted(reads - declared))}")

    for key, node in distinct_records(draft["nodes"], "nodes", errors):
        nodes[key] = node
        try:
            require(nonempty(node.get("label")) and nonempty(node.get("type")), "node needs nonempty label and type")
            require(node.get("scope") in {"concept", "study_specific"}, "invalid node scope")
            aliases = node.get("aliases")
            require(isinstance(aliases, list) and all(isinstance(alias, str) for alias in aliases),
                    "aliases must be an array of strings")
            node_sources[key] = checked_evidence(node, paragraphs, warnings, key)
            observed.update(node_sources[key])
        except (Invalid, TypeError) as error:
            errors.append(f"node {key}: {error}")
    for key, edge in distinct_records(draft["edges"], "edges", errors):
        edges[key] = edge
        try:
            require(edge.get("subject") in nodes and edge.get("object") in nodes, "edge endpoint does not exist")
            require(isinstance(edge.get("predicate"), str)
                    and re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", edge["predicate"]), "invalid snake_case predicate")
            require(isinstance(edge.get("conditions"), str), "conditions must be a string")
            if not edge["conditions"].strip():
                warnings.append(f"{key}: clarify empty conditions from the original")
            require(edge.get("claim_mode") in CLAIMS and edge.get("evidence_strength") in {"direct", "indirect"},
                    "invalid claim mode or evidence strength")
            observed.update(checked_evidence(edge, paragraphs, warnings, key))
        except (Invalid, TypeError) as error:
            errors.append(f"edge {key}: {error}")
    if reads - observed:
        errors.append(f"No substantive node or edge evidence for {', '.join(sorted(reads - observed))}")

    cross_merge = False
    for i, alignment in enumerate(draft["alignments"]):
        try:
            require(isinstance(alignment, dict), "expected an alignment record")
            scope, decision = alignment.get("scope"), alignment.get("decision")
            require(scope in {"cross_paper", "within_paper"}, "invalid alignment scope")
            require(decision in {"merged", "kept_separate", "undetermined"}, "invalid alignment decision")
            ids = ids_exist(alignment, "node_ids", nodes, optional=False)
            require(bool(ids) and len(ids) == len(set(ids)), "alignment must name distinct existing node IDs")
            if decision == "merged":
                require(len(ids) == 1, "merged alignment must name exactly one canonical node")
            if decision == "kept_separate":
                require(len(ids) >= 2, "kept_separate needs at least two retained node IDs")
            forms = alignment.get("surfaces")
            require(isinstance(forms, list) and len(forms) >= 2 and all(nonempty(form) for form in forms),
                    "alignment requires at least two nonempty surfaces")
            require(nonempty(alignment.get("rationale")), "alignment needs a rationale")
            evidence_sources = checked_evidence(alignment, paragraphs, warnings, f"alignment {i}")
            if scope == "cross_paper":
                require(len(evidence_sources) >= 2, "cross_paper alignment needs evidence from at least two articles")
                if decision == "merged":
                    require(evidence_sources <= node_sources.get(ids[0], set()),
                            "canonical node omits evidence from a source used to establish the merge")
                    cross_merge = True
                    if nodes[ids[0]]["scope"] == "study_specific":
                        warnings.append(f"{ids[0]}: independently verify that the study-specific objects are the same")
        except (Invalid, TypeError) as error:
            errors.append(f"alignments[{i}]: {error}")
    if not cross_merge:
        warnings.append("No cross-paper merged concept was recorded; review article terminology")
    if not draft["conflicts"]:
        warnings.append("No conflict was recorded; review differences in methods and conditions")

    conflicts = list(distinct_records(draft["conflicts"], "conflicts", errors))
    for key, item in conflicts:
        try:
            require(item.get("kind") in CONFLICTS and item.get("status") in {"unresolved", "resolved_by_source_scope"},
                    "invalid conflict category or status")
            require(nonempty(item.get("description")), "conflict needs a description")
            ids_exist(item, "node_ids", nodes)
            ids_exist(item, "edge_ids", edges)
            checked_evidence(item, paragraphs, warnings, key)
        except (Invalid, TypeError) as error:
            errors.append(f"conflict {key}: {error}")
    targets = set(nodes) | set(edges) | {key for key, _ in conflicts}
    for key, item in distinct_records(draft["uncertainties"], "uncertainties", errors):
        try:
            require(nonempty(item.get("description")), "uncertainty needs a description")
            ids_exist(item, "related_ids", targets)
        except (Invalid, TypeError) as error:
            errors.append(f"uncertainty {key}: {error}")
    if not draft["changes"]:
        errors.append("At least one actual change record is required")
    for i, item in enumerate(draft["changes"]):
        try:
            require(isinstance(item, dict) and item.get("action") in ACTIONS and nonempty(item.get("details")),
                    "change needs an action and details")
            ids = item.get("target_ids", [])
            require(isinstance(ids, list) and all(valid_id(key) for key in ids), "target_ids must be an array of IDs")
        except (Invalid, TypeError) as error:
            errors.append(f"changes[{i}]: {error}")

    if len(draft["queries"]) < 3:
        errors.append("At least three query specifications are required")
    for key, query in distinct_records(draft["queries"], "queries", errors):
        try:
            validate_query(query)
        except (Invalid, TypeError) as error:
            errors.append(f"query {key}: {error}")
    return errors, warnings, observed


def changes_between(earlier, current):
    require(isinstance(earlier, dict) and earlier.get("case_id") == current["case_id"],
            "previous graph must belong to the same case")
    result = {}
    for category in ("nodes", "edges"):
        descriptor = category[:-1]
        old = {row["id"] for row in earlier.get(category, [])}
        new = {row["id"] for row in current[category]}
        result.update({f"retained_{descriptor}_ids": sorted(old & new), f"added_{descriptor}_ids": sorted(new - old),
                       f"removed_{descriptor}_ids": sorted(old - new)})
    return result


def graphml(graph):
    root = ET.Element("graphml", xmlns="http://graphml.graphdrawing.org/xmlns")
    for role, fields in GRAPHML_FIELDS.items():
        for field, name in fields.items():
            ET.SubElement(root, "key", id=f"{role}_{field}", **{"for": role}, attr_name=name, attr_type="string")
    body = ET.SubElement(root, "graph", id="literature-evidence-graph", edgedefault="directed")
    for role, rows in (("node", graph["nodes"]), ("edge", graph["edges"])):
        for item in rows:
            attrs = {"id": item["id"]}
            if role == "edge":
                attrs.update({"source": item["subject"], "target": item["object"]})
            element = ET.SubElement(body, role, **attrs)
            for field in GRAPHML_FIELDS[role]:
                data = ET.SubElement(element, "data", key=f"{role}_{field}")
                value = item[field]
                data.text = json.dumps(value, ensure_ascii=False) if field == "evidence" else value
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def cell(value):
    return str(value).replace("|", r"\|").replace("\r\n", "<br>").replace("\n", "<br>").replace("\r", "<br>")


def table(headers, records):
    def render(values):
        return "| " + " | ".join(map(cell, values)) + " |"
    return [render(headers), render(["---"] * len(headers)), *(render(record) for record in records)]


def evidence_text(item):
    refs = item.get("evidence", [])
    return "; ".join(f'{ref["source_id"]}/{ref["paragraph_id"]}: “{ref["quote"]}”' for ref in refs)


def graph_markdown(graph):
    rows = ["# Literature evidence graph", "", f'Case ID: {graph["case_id"]}', f'Status: {graph["status"]}', "",
            "## Papers", ""]
    rows += table(["Source", "Title", "DOI", "Availability"],
                  ((row["source_id"], row.get("title") or "", row.get("doi") or "",
                    row.get("availability", "available")) for row in graph["papers"]))
    rows += ["", "## Nodes", ""]
    rows += table(["ID", "Label", "Type", "Scope", "Evidence"],
                  ((row["id"], row["label"], row["type"], row["scope"], evidence_text(row)) for row in graph["nodes"]))
    rows += ["", "## Edges", ""]
    rows += table(["ID", "Subject", "Predicate", "Object", "Conditions", "Claim", "Evidence"],
                  ((row["id"], row["subject"], row["predicate"], row["object"], row["conditions"],
                    row["claim_mode"], evidence_text(row)) for row in graph["edges"]))
    for title, field, keys in (("Alignments", "alignments", ("decision", "rationale")),
                                ("Conflicts", "conflicts", ("kind", "description")),
                                ("Uncertainty", "uncertainties", ("description",)),
                                ("Changes", "changes", ("action", "details"))):
        rows += ["", f"## {title}", ""]
        for row in graph[field]:
            fragments = [row[key] for key in keys]
            if row.get("evidence"):
                fragments.append(evidence_text(row))
            rows.append("- " + cell(" · ".join(fragments)))
        if not graph[field]:
            rows.append("None recorded.")
    return ("\n".join(rows) + "\n").encode("utf-8")


def query_markdown(queries):
    rows = ["# Executed literature queries"]
    for query in queries:
        rows += ["", f'## {query["id"]} · {query["question"]}', "", f'Type: {query["type"]}',
                 f'Executed: {str(query["executed"]).lower()}', f'Status: {query["status"]}',
                 f'Uncertainty: {query["uncertainty"] or "None recorded."}', "", "### Evidence subgraph", "",
                 'Matches: ' + json.dumps(query["matches"], ensure_ascii=False)]
        for record in chain(query["subgraph"]["nodes"], query["subgraph"]["edges"]):
            rows.append(f'- {record["id"]} · ' + cell(evidence_text(record)))
    return ("\n".join(rows) + "\n").encode("utf-8")


def run(args):
    output = Path(args.output_dir).resolve()
    try:
        candidate, index = read_json(args.candidate), read_json(args.index)
        errors, warnings, sources = verify(candidate, index)
    except (OSError, ValueError, TypeError, KeyError) as error:
        errors, warnings, sources = [str(error)], [], set()
    report = {"valid": not errors, "errors": errors, "warnings": warnings, "executed_queries": 0}
    if not errors:
        graph = {key: item for key, item in candidate.items() if key != "queries"}
        graph["schema_version"] = "1.0"
        if args.previous_graph:
            try:
                report["change_summary"] = changes_between(read_json(args.previous_graph), graph)
            except (OSError, ValueError, TypeError, KeyError) as error:
                errors.append(str(error))
                report["valid"] = False
    if errors:
        write_json(output / "validation.json", report)
        for error in errors:
            print(error, file=sys.stderr)
        return 2
    engine = Queries(graph)
    queries = [engine.run(query) for query in candidate["queries"]]
    report.update({"counts": {field: len(candidate[field]) for field in FIELDS},
                   "source_ids_with_evidence": sorted(sources), "executed_queries": len(queries),
                   "query_statuses": {row["id"]: row["status"] for row in queries}})
    write_json(output / "graph.json", graph)
    write_json(output / "query-results.json", {"case_id": candidate["case_id"], "queries": queries})
    atomic_write(output / "graph.md", graph_markdown(graph))
    atomic_write(output / "query-results.md", query_markdown(queries))
    atomic_write(output / "graph.graphml", graphml(graph))
    write_json(output / "validation.json", report)
    print(json.dumps({"valid": True, "output_dir": str(output), "counts": report["counts"],
                      "warnings": len(warnings)}, ensure_ascii=True))
    return 0
