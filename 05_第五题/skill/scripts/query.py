"""Execute declarative queries on a compiled graph. All endpoint filters use canonical IDs."""
import argparse
import sys
from graph import POLARITIES, RELATIONS, VOICES, ids_unique, nonblank
from sources import read, require, save


def compatible(left, right):
    return all(left[k] == right[k] for k in left.keys() & right.keys())


def readout_witnesses(first, last, reports):
    """Establish ownership before traversing a metric that multiple arms may share."""
    a, b = first["qualifiers"], last["qualifiers"]
    direct = reports.get((first["source_id"], first["from"], last["to"]), [])
    return [link["id"] for link in direct if link["local_endpoints"][1] == last["local_endpoints"][1]
            and compatible(link["qualifiers"], b)
            and compatible(a, link["qualifiers"]) and all(k in b or k in link["qualifiers"] for k in a)]


def run(graph, queries):
    node_map = {n["id"]: n for n in graph["nodes"]}
    edges = graph["edges"]
    relations = RELATIONS | set(graph.get("relation_defs", {}))
    ids_unique(queries, "query")
    answers = []
    for q in queries:
        mode = q["mode"]
        require(nonblank(q.get("question")), f"{q['id']}: missing question")
        allowed = {"id", "mode", "question", "limit_note"}
        extra = {"edges": {"filter"}, "compare": {"filter", "sources"}, "alignment": {"node", "decision"},
                 "path2": {"from", "relations", "to"}}.get(mode)
        require(extra is not None and set(q) <= allowed | extra, f"{q['id']}: unknown mode/field")
        selected, selected_nodes, paths, dec = [], set(), [], []
        grouping = {}
        state, limits = "supported", []
        if mode in {"edges", "compare"}:
            f = q.get("filter", {})
            valid = {"from", "to", "incident", "relation", "source_id", "voice", "polarity", "qualifiers"}
            require(isinstance(f, dict) and set(f) <= valid, "Unknown edge filter")
            for k in ("from", "to", "incident"):
                if k in f:
                    require(f[k] in node_map, f"Use a canonical ID: {f[k]}")
            for k, choices in (("relation", relations), ("voice", VOICES), ("polarity", POLARITIES),
                               ("source_id", graph["sources"])):
                if k in f:
                    require(f[k] in choices, f"Unknown {k}: {f[k]}")
            require(isinstance(f.get("qualifiers", {}), dict), "qualifiers filter must be an object")
            if mode == "compare":
                sids = q.get("sources", [])
                require(isinstance(sids, list) and len(set(sids)) >= 2 and set(sids) <= graph["sources"].keys(),
                        "compare requires actual source IDs")
                grouping = {sid: [] for sid in sids}
            for e in edges:
                if any(e.get(k) != v for k, v in f.items() if k not in {"incident", "qualifiers"}):
                    continue
                if "incident" in f and f["incident"] not in (e["from"], e["to"]):
                    continue
                if any(e["qualifiers"].get(k) != v for k, v in f.get("qualifiers", {}).items()):
                    continue
                if mode == "compare":
                    if e["source_id"] not in grouping:
                        continue
                    grouping[e["source_id"]].append(e["id"])
                selected.append(e)
            if grouping and not all(grouping.values()):
                state = "partial"
                limits.append("部分指定论文在该筛选条件下无匹配断言。")
        elif mode == "alignment":
            if "node" in q:
                require(q["node"] in node_map, f"Unknown canonical node {q['node']}")
            if "decision" in q:
                require(q["decision"] in {"merge", "distinct", "unresolved"}, "Unknown alignment decision")
            for d in graph["alignments"]:
                if "node" in q and q["node"] not in d["canonical_ids"]:
                    continue
                if "decision" in q and q["decision"] != d["decision"]:
                    continue
                dec.append(d)
                selected_nodes.update(d["canonical_ids"])
            if any(d["decision"] == "unresolved" for d in dec):
                state = "partial"
                limits.append("至少一组候选的身份仍待认定；见对齐记录中的逐篇依据。")
        else:
            require(q["from"] in node_map and ("to" not in q or q["to"] in node_map), "Unknown path endpoint")
            rels = q["relations"]
            require(isinstance(rels, list) and len(rels) == 2, "path2 requires two directed relations")
            require(all(r in relations for r in rels), "Unknown path predicate")
            hits = set()
            follow = {}
            reports = {}
            for e in edges:
                if e["voice"] != "own" or e["polarity"] != "affirmed":
                    continue
                follow.setdefault((e["source_id"], e["from"], e["relation"]), []).append(e)
                if e["relation"] == "reports":
                    reports.setdefault((e["source_id"], e["from"], e["to"]), []).append(e)
            for first in edges:
                if (first["from"] != q["from"] or first["relation"] != rels[0]
                        or first["voice"] != "own" or first["polarity"] != "affirmed"):
                    continue
                for last in follow.get((first["source_id"], first["to"], rels[1]), []):
                    if last["id"] == first["id"] or ("to" in q and q["to"] != last["to"]):
                        continue
                    if not compatible(first["qualifiers"], last["qualifiers"]):
                        continue
                    if last["relation"] == "has_value" and node_map[first["to"]]["kind"] == "metric":
                        if node_map[last["to"]]["scope"] != "instance":
                            continue
                        witnesses = readout_witnesses(first, last, reports)
                        if not witnesses:
                            continue
                        hits.update(witnesses)
                    hits.update([first["id"], last["id"]])
                    paths.append([first["id"], last["id"]])
            selected = [e for e in edges if e["id"] in hits]
        for e in selected:
            selected_nodes.update([e["from"], e["to"]])
        if not (selected or dec):
            state = "no_evidence"
            limits.append("查询已执行，本次已抽取图谱内无匹配证据；不能据此排除现实中的关系。")
        if q.get("limit_note"):
            limits.append(q["limit_note"])
        answers.append(dict(id=q["id"], question=q["question"], executed=q, status=state,
                            grouped_edge_ids=grouping, paths=paths, alignments=dec,
                            subgraph=dict(nodes=[node_map[k] for k in sorted(selected_nodes)], edges=selected),
                            limits=limits))
    return answers


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for k in ("graph", "queries", "output"):
        parser.add_argument(k)
    args = parser.parse_args()
    result = run(read(args.graph), read(args.queries))
    save(args.output, result)
    for q in result:
        print(q["id"], q["status"], len(q["subgraph"]["edges"]), "edges", len(q["alignments"]), "alignment decisions")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, IndexError, TypeError, OSError) as exc:
        sys.exit(f"query: {type(exc).__name__}: {exc}")
