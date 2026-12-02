"""Compile source-local annotations into a graph with replayable provenance."""
import argparse
from collections import Counter
import re
import sys
from sources import read, require, save

KINDS = set("method material task metric finding researcher sample model dataset condition quantity other".split())
SCOPES = {"concept", "instance"}
RELATIONS = set("uses applies_to measures evaluated_on compared_with outperforms supports contradicts reports associated_with has_value under_condition defined_as authored_by part_of".split())
VOICES = {"own", "cited", "hypothesis"}
POLARITIES = {"affirmed", "negated", "uncertain"}


def nonblank(s):
    return isinstance(s, str) and bool(s.strip())


class Evidence:
    def __init__(self, index):
        self.rows = {(r["source_id"], r["paragraph_id"]): r for r in index["paragraphs"]}

    def resolve(self, entries, mention=False):
        require(isinstance(entries, list) and entries, "Missing evidence list")
        found = []
        for ent in entries:
            require(isinstance(ent, list) and len(ent) in ((3, 4) if mention else (3,)),
                    f"Bad evidence tuple {ent!r}")
            sid, pid, quote = ent[:3]
            row = self.rows.get((sid, pid))
            require(row is not None, f"Unknown source/paragraph: {(sid, pid)}")
            require(nonblank(quote), f"Empty quote in {sid}/{pid}")
            pos = row["text"].find(quote)
            require(pos >= 0, f"{sid}/{pid}: verbatim quote absent: {quote!r}")
            ref = dict(source_id=sid, paragraph_id=pid, quote=quote, start=pos, end=pos + len(quote),
                       file=row["file"], locator=row["locator"])
            if mention:
                surface = ent[-1]
                require(nonblank(surface) and surface in quote, f"Mention {surface!r} absent from quote")
                ref["surface"] = surface
            found.append(ref)
        return found


def ids_unique(records, what):
    keys = [row["id"] for row in records]
    require(all(nonblank(k) for k in keys) and len(keys) == len(set(keys)), f"Duplicate/empty {what} id")


def compile_graph(index, draft):
    ev = Evidence(index)
    relation_defs = draft.get("relation_defs", {})
    require(isinstance(relation_defs, dict), "relation_defs must be an object")
    for name, spec in relation_defs.items():
        require(name not in RELATIONS and nonblank(name) and isinstance(spec, dict)
                and nonblank(spec.get("meaning")), f"Missing or conflicting predicate definition: {name}")
        for key in ("from_kinds", "to_kinds"):
            require(isinstance(spec.get(key), list) and spec[key] and set(spec[key]) <= KINDS,
                    f"{name}: invalid {key}")
    raw = {}
    links = {}
    for n in draft["nodes"]:
        key = n["id"]
        require(nonblank(key) and key not in raw and nonblank(n["label"]), f"Invalid/duplicate node {key}")
        require(n["kind"] in KINDS and n["scope"] in SCOPES, f"{key}: unknown kind/scope")
        refs = ev.resolve(n["evidence"], mention=True)
        sources = {e["source_id"] for e in refs}
        require(len(sources) == 1, f"{key}: start with one paper per candidate")
        raw[key] = dict(id=key, label=n["label"], kind=n["kind"], scope=n["scope"],
                        source_id=next(iter(sources)), evidence=refs)
        links[key] = key

    def leader(key):
        require(key in raw, f"Unknown node {key}")
        while links[key] != key:
            key = links[key]
        return key

    decisions = []
    pairs = set()
    identities = {}
    for d in draft.get("alignments", []):
        a, b = d["left"], d["right"]
        pair = frozenset((a, b))
        require(a in raw and b in raw and a != b and pair not in pairs, f"Bad/repeated alignment {a}/{b}")
        pairs.add(pair)
        action = d["decision"]
        require(action in {"merge", "distinct", "unresolved"} and nonblank(d["reason"]), f"{pair}: decision/reason")
        refs = ev.resolve(d["evidence"])
        for key in (a, b):
            mentions = raw[key]["evidence"]
            require(any(r["source_id"] == m["source_id"] and
                        (r["paragraph_id"] == m["paragraph_id"] or m["surface"] in r["quote"])
                        for r in refs for m in mentions), f"{key}: decision lacks a trace to this candidate")
        if action == "merge":
            require(raw[a]["kind"] == raw[b]["kind"] and raw[a]["scope"] == raw[b]["scope"],
                    f"Merge crosses type/scope: {a}/{b}")
            left, right = leader(a), leader(b)
            keys = {identities[k] for k in (left, right) if k in identities}
            if raw[a]["source_id"] != raw[b]["source_id"] and raw[a]["scope"] == "instance":
                identity = d.get("identity", {})
                require(isinstance(identity, dict), f"Bad instance identity: {a}/{b}")
                identifier, version = identity.get("identifier"), identity.get("version")
                require(nonblank(identifier) and re.fullmatch(r"(?:https?://|urn:|ark:|swh:|hdl:|(?:doi:)?10\.\d{4,9}/)\S+",
                                                              identifier, re.IGNORECASE)
                        and nonblank(version) and identifier != version,
                        f"Cross-source instance merge requires a persistent identifier and version: {a}/{b}")
                for key in (a, b):
                    surfaces = [m["surface"] for m in raw[key]["evidence"]]
                    require(any(r["source_id"] == raw[key]["source_id"] and
                                all(re.search(r"(?<!\w)" + re.escape(v) + r"(?![\w/:-]|\.\w)", r["quote"])
                                    for v in (identifier, version)) and
                                any(term in r["quote"] for term in surfaces) for r in refs),
                            f"{key}: identifier and version need joint mention evidence")
                keys.add((identifier, version))
            require(len(keys) <= 1, f"Transitive instance identity conflict: {a}/{b}")
            if keys:
                identities[left] = keys.pop()
            links[right] = left
        decisions.append({**d, "evidence": refs})
    for d in decisions:
        if d["decision"] != "merge":
            require(leader(d["left"]) != leader(d["right"]), f"Transitive merge violates {d['decision']}: {d}")
    nodes = {}
    for key, n in raw.items():
        root = leader(key)
        row = nodes.setdefault(root, {k: raw[root][k] for k in ("id", "label", "kind", "scope")})
        row.setdefault("members", []).append({"id": key, "label": n["label"], "source_id": n["source_id"]})
        row.setdefault("evidence", []).extend(n["evidence"])
    for n in nodes.values():
        n["aliases"] = sorted({r["surface"] for r in n["evidence"]})
    for d in decisions:
        d["canonical_ids"] = [leader(d[k]) for k in ("left", "right")]

    edges = []
    ids_unique(draft["edges"], "edge")
    for edge in draft["edges"]:
        eid = edge["id"]
        s, t = edge["from"], edge["to"]
        source, target = leader(s), leader(t)
        rel, voice, polarity = edge["relation"], edge["voice"], edge["polarity"]
        require((rel in RELATIONS or rel in relation_defs) and voice in VOICES and polarity in POLARITIES,
                f"{eid}: relation/voice/polarity")
        if rel == "measures" and raw[t]["kind"] == "metric":
            require(raw[s]["kind"] not in {"finding", "quantity"},
                    f"{eid}: a readout cannot measure its metric; use metric -> has_value -> observed readout")
        if rel in relation_defs:
            spec = relation_defs[rel]
            require(raw[s]["kind"] in spec["from_kinds"] and raw[t]["kind"] in spec["to_kinds"],
                    f"{eid}: endpoints violate declared direction/types of {rel}")
        refs = ev.resolve(edge["evidence"])
        sid = refs[0]["source_id"]
        require(all(r["source_id"] == sid for r in refs) and raw[s]["source_id"] == sid
                and raw[t]["source_id"] == sid, f"{eid}: claim crosses paper boundaries")
        q = edge.get("qualifiers", {})
        require(isinstance(q, dict) and all(nonblank(k) and nonblank(v) for k, v in q.items()),
                f"{eid}: qualifiers must map keys to quoted spans")
        for k, v in q.items():
            require(any(v in r["quote"] for r in refs), f"{eid}: qualifier {k}={v!r} lacks quoted support")
        strength = {"own": "direct_report", "cited": "secondary_report", "hypothesis": "speculative"}[voice]
        edges.append(dict(id=eid, source_id=sid, relation=rel, **{"from": source, "to": target},
                          local_endpoints=[s, t], voice=voice, polarity=polarity,
                          evidence_class=strength, qualifiers=q, evidence=refs))
    issues = []
    for issue in draft.get("issues", []):
        require(all(nonblank(issue.get(k)) for k in ("category", "detail", "next_step")), f"Bad issue: {issue}")
        issues.append({**issue, "evidence": ev.resolve(issue["evidence"]) if issue.get("evidence") else []})

    def norm(x):
        return re.sub(r"[\s_-]+", "", x).casefold()

    # This is a review queue. Neither string equality nor a missing match decides identity.
    alias_index = {}
    for key, row in raw.items():
        for term in {row["label"], *(r["surface"] for r in row["evidence"])}:
            if norm(term):
                alias_index.setdefault(norm(term), set()).add(key)
    pending = set()
    for keys in alias_index.values():
        for a in keys:
            for b in keys:
                if a < b and raw[a]["source_id"] != raw[b]["source_id"] and leader(a) != leader(b):
                    if frozenset((a, b)) not in pairs:
                        pending.add((a, b))
    coverage = {}
    for sid in index["sources"]:
        coverage[sid] = dict(indexed_paragraphs=sum(s == sid for s, _ in ev.rows),
                             local_nodes=sum(n["source_id"] == sid for n in raw.values()),
                             edges=sum(e["source_id"] == sid for e in edges),
                             cited_paragraphs=sorted({r["paragraph_id"] for item in [*raw.values(), *edges]
                                                      for r in item["evidence"] if r["source_id"] == sid}))
    return dict(version="1.1", sources=index["sources"], nodes=list(nodes.values()), edges=edges,
                alignments=decisions, issues=issues, alignment_review=sorted(pending),
                coverage=coverage, relation_defs=relation_defs,
                relation_counts=dict(Counter(e["relation"] for e in edges)))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ("index", "annotations", "graph"):
        p.add_argument(k)
    args = p.parse_args()
    graph = compile_graph(read(args.index), read(args.annotations))
    save(args.graph, graph)
    print("nodes", len(graph["nodes"]), "edges", len(graph["edges"]), "candidate pairs to review", len(graph["alignment_review"]))


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
        sys.exit(f"graph: {type(exc).__name__}: {exc}")
