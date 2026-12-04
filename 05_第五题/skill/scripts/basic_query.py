"""Run ordered searches and untruncated bounded graph traversals."""
from collections import deque

from common import folded, nonempty
from graph import require

CLAIMS = {"direct", "secondary_report", "hypothesis", "negative"}
MODES = {
    "search_nodes": {"text", "node_type", "source_id"},
    "neighbors": {"node", "direction", "predicate", "source_id"},
    "paths": {"from", "to", "max_depth", "directed"},
    "find_relations": {"predicate", "text", "source_id", "claim_mode"},
}


def validate(query):
    mode = query.get("type")
    require(isinstance(mode, str) and mode in MODES, "unknown query type")
    require(nonempty(query.get("question")), "question must be a nonempty string")
    knobs = MODES[mode]
    known = {"id", "question", "type"} | knobs
    require(not (query.keys() - known), "unknown query field, including any asserted execution status")
    mandatory = {"search_nodes": ("text",), "neighbors": ("node",), "paths": ("from", "to")}.get(mode, ())
    require(all(nonempty(query.get(field)) for field in mandatory), "missing query input")
    for field in knobs - {"max_depth", "directed"}:
        if field in query:
            require(nonempty(query[field]), f"invalid query {field}")
    if mode == "paths":
        depth = query.get("max_depth", 3)
        require(type(depth) is int and 1 <= depth <= 8, "max_depth must be an integer between 1 and 8")
        require(type(query.get("directed", True)) is bool, "directed must be boolean")
    if mode == "neighbors":
        require(query.get("direction", "both") in {"in", "out", "both"}, "invalid direction")
    if mode == "find_relations":
        require(any(key in query for key in knobs), "find_relations requires at least one filter")
        require("claim_mode" not in query or query["claim_mode"] in CLAIMS, "invalid claim_mode")


def sources(record):
    return {ref["source_id"] for ref in record["evidence"]}


class Queries:
    def __init__(self, graph):
        self.nodes = {item["id"]: item for item in graph["nodes"]}
        self.edges = {item["id"]: item for item in graph["edges"]}

    def resolve(self, term):
        term = term.strip()
        if term in self.nodes:
            return [term]
        term = folded(term)
        full, partial = [], []
        for key, node in self.nodes.items():
            labels = [folded(label) for label in [node["label"], *node["aliases"]]]
            if term in labels:
                full.append(key)
            elif any(term in label for label in labels):
                partial.append(key)
        return full or partial

    def walk(self, start, stop, depth, directed):
        links = {ident: [] for ident in self.nodes}
        for id_, edge in self.edges.items():
            left, right = edge["subject"], edge["object"]
            links[left].append((right, id_))
            if not directed and left != right:
                links[right].append((left, id_))
        paths = []
        frontier = deque([([start], [])])
        while frontier:
            nodes, edges = frontier.popleft()
            if nodes[-1] == stop:
                paths.append({"nodes": nodes, "edges": edges})
            elif len(edges) < depth:
                for neighbor, id_ in links[nodes[-1]]:
                    if neighbor not in nodes:
                        frontier.append((nodes + [neighbor], edges + [id_]))
        return paths

    def run(self, query):
        mode = query["type"]
        node_ids, edge_ids = set(), set()
        match, reason, status = [], None, "answered"
        scope = query.get("source_id")

        def add_edges(ids):
            edge_ids.update(ids)
            node_ids.update(self.edges[key][side] for key in ids for side in ("subject", "object"))

        if mode == "search_nodes":
            term = folded(query["text"])
            match = [id_ for id_, node in self.nodes.items()
                     if (not scope or scope in sources(node))
                     and ("node_type" not in query or query["node_type"] == node["type"])
                     and any(term in folded(word) for word in [id_, node["label"], *node["aliases"]])]
            node_ids.update(match)
        elif mode == "neighbors":
            choices = self.resolve(query["node"])
            if len(choices) == 1:
                node = choices[0]
                node_ids.add(node)
                direction = query.get("direction", "both")
                for key, edge in self.edges.items():
                    if scope and scope not in sources(edge) or "predicate" in query and edge["predicate"] != query["predicate"]:
                        continue
                    if ((direction in {"out", "both"} and edge["subject"] == node) or
                            (direction in {"in", "both"} and edge["object"] == node)):
                        match.append(key)
                add_edges(match)
            elif choices:
                match, status = choices, "ambiguous"
                node_ids.update(choices)
        elif mode == "paths":
            start, stop = self.resolve(query["from"]), self.resolve(query["to"])
            if len(start) > 1 or len(stop) > 1:
                match = list(dict.fromkeys([*(start if len(start) > 1 else []), *(stop if len(stop) > 1 else [])]))
                status = "ambiguous"
                node_ids.update(match)
            elif start and stop:
                match = self.walk(start[0], stop[0], query.get("max_depth", 3), query.get("directed", True))
                for path in match:
                    node_ids.update(path["nodes"])
                    add_edges(path["edges"])
        else:
            term = folded(query["text"]) if "text" in query else None
            for key, edge in self.edges.items():
                if scope and scope not in sources(edge):
                    continue
                if any(edge[name] != query[name] for name in ("predicate", "claim_mode") if name in query):
                    continue
                start, stop = edge["subject"], edge["object"]
                searchable = (key, start, stop, self.nodes[start]["label"], self.nodes[stop]["label"],
                              edge["predicate"], edge["conditions"])
                if term is None or any(term in folded(word) for word in searchable):
                    match.append(key)
            add_edges(match)
        if status == "ambiguous":
            reason = "More than one anchor matches at the same priority; select a single node ID."
        elif not match:
            status = "no_result"
            window = ", ".join(f"{key}={query[key]!r}" for key in sorted(MODES[mode]) if key in query)
            reason = f"No matching recorded evidence under the applied {mode} parameters ({window})."
        return {"id": query["id"], "question": query["question"], "type": mode, "executed": True,
                "status": status, "matches": match,
                "subgraph": {"nodes": [node for key, node in self.nodes.items() if key in node_ids],
                             "edges": [edge for key, edge in self.edges.items() if key in edge_ids]},
                "uncertainty": reason}
