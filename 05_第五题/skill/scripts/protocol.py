"""Normalize the public and historical candidate protocols for the same graph engine."""
import re
from itertools import combinations

from caseio import known_status
from common import Invalid, digest, nonempty, valid_id
from graph import KINDS, RULES, records, require
from intake import doi_value

CLAIMS = {"direct": ("own", "affirmed"), "secondary_report": ("cited", "affirmed"),
          "hypothesis": ("hypothesis", "uncertain"), "negative": ("own", "negated")}
ALIGN = {"merged": "merge", "kept_separate": "distinct", "undetermined": "unresolved"}
AVAILABLE = {"available": "available", "aggregate_only": "partial"}


def source_of(ref):
    if isinstance(ref, dict):
        return ref.get("source_id")
    return ref[0] if isinstance(ref, list) and ref else None


def quote_of(ref):
    if isinstance(ref, dict):
        return ref.get("quote")
    return ref[2] if isinstance(ref, list) and len(ref) >= 3 else None


def claim_evidence(ref):
    return {key: value for key, value in ref.items() if key != "surface"} if isinstance(ref, dict) else ref[:3]


def references(item):
    value = item.get("evidence")
    require(isinstance(value, list) and value, "nonempty evidence array required")
    require(all(nonempty(source_of(ref)) and nonempty(quote_of(ref)) for ref in value),
            "each evidence item must supply a source and contiguous quote")
    return value


def source_status(record):
    default = AVAILABLE.get(record["status"])
    if default:
        return "partial" if record.get("unavailable_reasons") else default
    return "unreadable" if any(row["category"] == "parse_failure" for row in
                               record.get("unavailable_reasons", [])) else "missing"


def paper_records(candidate, index, diagnostics):
    result = {}
    if "papers" not in candidate:
        return result
    for number, paper in records(candidate, "papers", diagnostics, False):
        source = paper.get("source_id")
        try:
            require(nonempty(source) and source in index["sources"] and source not in result,
                    "paper source_id must be unique and present in the material index")
            indexed = index["sources"][source]
            status = paper.get("status", paper.get("availability"))
            require(status is None or status == source_status(indexed)
                    or status == "partial" and indexed["status"] == "available",
                    "paper availability differs from the material index")
            for key in ("doi", "title", "authors", "license"):
                supplied, actual = paper.get(key), indexed.get(key)
                if key == "doi":
                    supplied, actual = doi_value(supplied), doi_value(actual)
                require(not supplied or not actual or actual == supplied, f"paper {key} disagrees with the index")
            file_sha = paper.get("file_sha256")
            if file_sha:
                known = {name: index["files"][name] for name in indexed["files"]}
                require(file_sha in known.values() if isinstance(file_sha, str) else file_sha == known,
                        "paper file hashes disagree with the index")
            result[source] = paper
        except (Invalid, TypeError) as error:
            diagnostics.error(f"papers/{number}", error, source if isinstance(source, str) else None)
    if set(result) != set(index["sources"]):
        diagnostics.error("papers", "register every indexed source, including any missing independent paper")
    return result


def declared_types(summary):
    value = summary.get("entity_types")
    if isinstance(value, dict):
        value = list(value)
    if isinstance(value, list) and value and all(valid_id(item) for item in value):
        return frozenset(value)
    return KINDS


def normalize(candidate, index, summary, settings, diagnostics, summaries=False):
    require(isinstance(candidate, dict), "candidate must be an object")
    work = dict(candidate)
    work["status"] = known_status(candidate.get("status"), settings) or candidate.get("status")
    paper_meta = paper_records(candidate, index, diagnostics)
    kinds = declared_types(summary)
    node_records = list(records(candidate, "nodes", diagnostics))
    public_ids = {item["id"] for _, item in node_records}
    nodes, members, alignments = [], {}, []
    for number, item in node_records:
        key = item["id"]
        try:
            refs = references(item)
            label, aliases = item.get("label"), item.get("aliases", [])
            require(nonempty(label), "node requires a readable label")
            require(isinstance(aliases, list) and all(nonempty(name) and
                    any(name in quote_of(ref) for ref in refs) for name in aliases),
                    "each alias must occur in a claimed original quote")
            kind = item.get("type", item.get("kind"))
            require("kind" not in item or item["kind"] == kind, "node type and kind disagree")
            scope = "instance" if item.get("scope") == "study_specific" else item.get("scope")
            by_source = {}
            for ref in refs:
                by_source.setdefault(source_of(ref), []).append(ref)
            local_ids = {}
            for position, (source, group) in enumerate(sorted(by_source.items())):
                local = key if position == 0 else f'{key}.source-{digest(source.encode("utf-8"))[:16]}'
                require(local == key or local not in public_ids, "generated local ID collides with a candidate ID")
                local_ids[source] = local
                local_aliases = [name for name in aliases if any(name in quote_of(ref) for ref in group)]
                active_refs = []
                for ref in group:
                    if isinstance(ref, dict) and "surface" not in ref and label not in ref["quote"]:
                        surface = next((alias for alias in local_aliases if alias in ref["quote"]), None)
                        require(surface is not None, "node evidence needs a literal name or an explicit surface")
                        ref = {**ref, "surface": surface}
                    active_refs.append(ref)
                nodes.append({**item, "id": local, "kind": kind, "scope": scope,
                              "aliases": local_aliases, "evidence": active_refs})
            members[key] = local_ids
            for left, right in combinations(local_ids, 2):
                alignments.append({"left": local_ids[left], "right": local_ids[right], "decision": "merge",
                                   "scope": "cross_paper", "reason": "One candidate entity with article-local evidence.",
                                   "surfaces": [label, label], "identity": item.get("identity", {}),
                                   "evidence": [claim_evidence(ref) for ref in refs if source_of(ref) in {left, right}]})
                if summaries:
                    alignments[-1]["_implicit"] = True
        except (Invalid, TypeError) as error:
            diagnostics.error(f"nodes/{number}", error, key)
    work["nodes"] = nodes
    work["_public_node_ids"] = sorted(public_ids)

    definitions = candidate.get("relation_defs", {})
    require(isinstance(definitions, dict), "relation_defs must be an object")
    extra = {name: value for name, value in definitions.items()}
    custom = {}
    edges = []
    kinds_by_id = {row["id"]: row["kind"] for row in nodes}
    for number, item in records(candidate, "edges", diagnostics):
        key = item["id"]
        source = None
        try:
            refs = references(item)
            sources = {source_of(ref) for ref in refs}
            require(len(sources) == 1, "split article-specific statements into separate edges")
            source = next(iter(sources))
            ends = []
            for new, old in (("subject", "from"), ("object", "to")):
                node_id = item.get(new, item.get(old))
                require(old not in item or item[old] == node_id, f"{new} and {old} disagree")
                local = members.get(node_id, {}).get(source)
                require(local is not None, "edge endpoints must have node evidence from the edge source")
                ends.append(local)
            start, finish = ends
            relation = item.get("predicate", item.get("relation"))
            require(nonempty(relation) and ("predicate" not in item or re.fullmatch(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*", relation)),
                    "predicate must use lowercase snake_case")
            require("relation" not in item or relation == item["relation"], "predicate and relation disagree")
            if relation == "applied_to" and relation not in extra:
                left, right = RULES["applies_to"]
                extra[relation] = {"meaning": "Method or task applied to the object",
                                   "from_kinds": left.split(), "to_kinds": right.split()}
            elif "predicate" in item and relation not in RULES and relation not in extra:
                custom.setdefault(relation, []).append((kinds_by_id[start], kinds_by_id[finish]))
            if "claim_mode" in item:
                voice, polarity = CLAIMS[item["claim_mode"]]
                require(item.get("voice", voice) == voice and item.get("polarity", polarity) == polarity,
                        "claim_mode disagrees with voice or polarity")
            else:
                voice, polarity = item.get("voice"), item.get("polarity")
            strength = item.get("evidence_strength", "direct" if voice == "own" else "indirect")
            require(strength in {"direct", "indirect"}, "evidence_strength must be direct or indirect")
            conditions = item.get("conditions", item.get("qualifiers", {}))
            if nonempty(conditions) or isinstance(conditions, list):
                conditions = {"condition": conditions}
            elif conditions == "":
                conditions = {}
            require(isinstance(conditions, dict), "conditions must be a literal string, list or object")
            if "conditions" in item and "qualifiers" in item:
                require(conditions == item["qualifiers"], "conditions and qualifiers disagree")
            edges.append({**item, "from": start, "to": finish, "relation": relation, "evidence": refs,
                          "qualifiers": conditions, "voice": voice, "polarity": polarity,
                          "evidence_strength": strength})
            if summaries:
                edges[-1]["_descriptive_condition"] = (
                    isinstance(item.get("conditions"), str) and "qualifiers" not in item
                )
        except (Invalid, TypeError, KeyError) as error:
            diagnostics.error(f"edges/{number}", error, key, source)
    for key, pairs in custom.items():
        extra[key] = {"meaning": f"Author-supplied predicate {key}",
                      "from_kinds": sorted({left for left, _ in pairs}), "to_kinds": sorted({right for _, right in pairs})}
    work["edges"], work["relation_defs"] = edges, extra

    for number, item in records(candidate, "alignments", diagnostics, False):
        if "node_ids" not in item:
            alignments.append(item)
            continue
        try:
            keys, scope, surfaces = item["node_ids"], item.get("scope"), item.get("surfaces")
            canonical = summaries and isinstance(keys, list) and len(keys) == 1 and item.get("decision") == "merged"
            require(isinstance(keys, list) and (canonical or len(keys) >= 2) and len(set(keys)) == len(keys) and
                    all(key in members for key in keys), "alignment must name distinct existing nodes")
            require(isinstance(surfaces, list) and len(surfaces) >= 2 and all(nonempty(v) for v in surfaces),
                    "alignment requires at least two readable surface descriptions")
            require(scope in {"cross_paper", "within_paper"}, "alignment must declare its article scope")
            refs = references(item)
            supported = {source_of(ref) for ref in refs}
            require(len(supported) >= 2 if scope == "cross_paper" else len(supported) == 1,
                    "alignment evidence does not support its article scope")
            pairs = []
            if canonical:
                local_ids = members[keys[0]]
                require(supported <= local_ids.keys(), "a canonical node must retain each original used in its merge")
                sides = sorted(supported)
                pairs = [(local_ids[a], local_ids[b], a, b)
                         for a, b in (combinations(sides, 2) if len(sides) > 1 else [(sides[0], sides[0])])]
                replaced = {frozenset((left, right)) for left, right, _, _ in pairs}
                inherited = {frozenset((record["left"], record["right"])): record.get("identity")
                             for record in alignments if record.get("_implicit")}
                alignments[:] = [record for record in alignments if not (
                    record.get("_implicit") and frozenset((record["left"], record["right"])) in replaced)]
            for key_a, key_b in combinations(keys, 2):
                choices = [(a, b) for a in members[key_a].keys() & supported
                           for b in members[key_b].keys() & supported if (a != b) == (scope == "cross_paper")]
                require(bool(choices), "both nodes need evidence under the declared article scope")
                for a, b in sorted(choices):
                    pairs.append((members[key_a][a], members[key_b][b], a, b))
            require({source for pair in pairs for source in pair[2:]} == supported,
                    "alignment evidence includes an unrelated article")
            for left, right, a, b in pairs:
                stitched = {**item, "left": left, "right": right, "decision": ALIGN[item["decision"]],
                            "reason": item.get("rationale"), "evidence": [ref for ref in refs if source_of(ref) in {a, b}]}
                if canonical:
                    stitched["_canonical_alignment"] = True
                    stitched.setdefault("identity", inherited.get(frozenset((left, right))) or {})
                if len(pairs) > 1 and "id" in stitched:
                    stitched["id"] = f'{stitched["id"]}.{len(alignments)}'
                alignments.append(stitched)
        except (Invalid, TypeError, KeyError) as error:
            diagnostics.error(f"alignments/{number}", error, item.get("id"))
    work["alignments"] = alignments

    conflicts = []
    for _, item in records(candidate, "conflicts", diagnostics):
        row = dict(item)
        if "description" in row:
            row.setdefault("detail", row["description"])
        node_ids = row.get("node_ids")
        if isinstance(node_ids, list) and all(valid_id(key) for key in node_ids):
            evidence_sources = {source_of(ref) for ref in row.get("evidence", [])}
            row["node_ids"] = [local for key in node_ids
                               for local in ([value for source, value in members.get(key, {}).items()
                                              if source in evidence_sources] or [key])]
        conflicts.append(row)
    work["conflicts"] = conflicts
    issues = candidate.get("issues", [])
    require(isinstance(issues, list), "issues must be an array")
    valid_targets = public_ids | {edge["id"] for edge in edges}
    issues = list(issues)
    for number, item in records(candidate, "uncertainties", diagnostics, False):
        related = item.get("related_ids", [])
        if not isinstance(related, list) or not all(valid_id(key) and key in valid_targets for key in related):
            diagnostics.error(f"uncertainties/{number}", "unknown related ID", item.get("id"))
        issues.append({**item, "category": item.get("category", "unknown"), "detail": item.get("description"),
                       "next_step": item.get("next_step", "Read the indicated source or obtain the missing material.")})
    work["issues"] = issues
    return work, paper_meta, kinds


def expose_graph(graph, paper_meta, index):
    graph["schema_version"] = "1.0"
    graph["papers"] = []
    for key, info in sorted(graph["sources"].items()):
        proposed = paper_meta.get(key, {})
        fields = {name: proposed[name] for name in ("title", "authors", "doi", "license")
                  if name in proposed and not info.get(name)}
        graph["papers"].append({**fields, **info, "source_id": key, "status": source_status(info),
                                "candidate_metadata_fields": sorted(fields),
                                "file_sha256": {name: index["files"][name] for name in info["files"]}})
    for node in graph["nodes"]:
        node["type"] = node["kind"]
        if node["scope"] == "instance":
            node["scope"] = "study_specific"
    for edge in graph["edges"]:
        voice, polarity = edge["voice"], edge["polarity"]
        claim = ("negative" if polarity == "negated" else "secondary_report" if voice == "cited" else
                 "hypothesis" if voice == "hypothesis" else "direct")
        edge.update({"subject": edge["from"], "object": edge["to"], "predicate": edge["relation"],
                     "conditions": edge.get("conditions", edge["qualifiers"]),
                     "claim_mode": edge.get("claim_mode", claim)})
    for conflict in graph["conflicts"]:
        conflict.setdefault("description", conflict["detail"])
    graph["uncertainties"] = [{**row, "description": row["detail"]} for row in graph["issues"]]
    for row in graph["alignments"]:
        row["decision"] = next((public for public, native in ALIGN.items() if native == row["decision"]), row["decision"])
        row.setdefault("node_ids", [row["left_canonical"], row["right_canonical"]])
        row.setdefault("rationale", row["reason"])
        row.setdefault("scope", "cross_paper" if len({ref["source_id"] for ref in row["evidence"]}) > 1 else "within_paper")
    if graph["changes"][0]["action"] == "initial":
        graph["changes"][0]["action"] = "initial_build"
    return graph
