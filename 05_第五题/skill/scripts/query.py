"""Execute typed graph queries and preserve the exact evidence subgraph."""
from collections import defaultdict, deque

from common import Invalid, folded, json_bytes, nonempty
from graph import DECISIONS, KINDS, POLARITIES, VOICES, records, require
from protocol import ALIGN

FILTERS = {"from", "to", "incident", "relation", "source_id", "voice", "polarity", "qualifiers"}
CLAIM_MODES = {"own": ("voice", "own"), "secondary_report": ("voice", "cited"),
               "cited": ("voice", "cited"), "hypothesis": ("voice", "hypothesis"),
               "negative": ("polarity", "negated"), "affirmed": ("polarity", "affirmed"),
               "uncertain": ("polarity", "uncertain"), "direct": ("claim_mode", "direct")}
PARAMETERS = {
    "search_nodes": {"text", "node_type", "source_id"},
    "neighbors": {"node", "direction", "predicate", "source_id"},
    "paths": {"from", "to", "max_depth", "directed", "predicate", "source_id"},
    "find_relations": {"predicate", "text", "source_id", "claim_mode"},
    "edges": {"filter"},
    "compare": {"sources", "filter"},
    "alignment": {"node", "decision"},
    "path2": {"from", "to", "relations", "source_id"},
}
PATH_LIMIT = 100
EXPANSION_LIMIT = 20000


def match_fields(actual, expected):
    return all(key in actual and actual[key] == value for key, value in expected.items())


def qualifiers_compatible(*edges):
    known = {}
    for edge in edges:
        for key, value in edge["qualifiers"].items():
            if key in known and known[key] != value:
                return False
            known[key] = value
    return True


class QueryRunner:
    def __init__(self, graph):
        self.graph = graph
        self.modern = "schema_version" in graph
        self.nodes = {item["id"]: item for item in graph["nodes"]}
        self.edges = {item["id"]: item for item in graph["edges"]}
        self.local = {}
        self.names = defaultdict(set)
        self.outgoing, self.incoming, self.by_source = defaultdict(list), defaultdict(list), defaultdict(list)
        for key, node in self.nodes.items():
            for local in node["member_ids"]:
                self.local[local] = key
            for name in [node["label"], *node["aliases"]]:
                self.names[folded(name)].add(key)
        for edge in self.edges.values():
            self.outgoing[edge["from"]].append(edge)
            self.incoming[edge["to"]].append(edge)
            self.by_source[edge["source_id"]].append(edge)

    def lookup(self, term, source=None):
        def scope(ids):
            return sorted({key for key in ids if not source or source in self.nodes[key]["source_ids"]})
        if term in self.local:
            return scope([self.local[term]])
        text = folded(term)
        exact = scope(self.names.get(text, []))
        if exact:
            return exact
        return scope(key for term, keys in self.names.items() if text in term for key in keys)

    def validate_filter(self, values):
        require(isinstance(values, dict) and values.keys() <= FILTERS, "unknown or invalid edge filter")
        for field, value in values.items():
            if field == "qualifiers":
                require(isinstance(value, dict) and value, "filter qualifiers must be a nonempty object")
            else:
                require(nonempty(value), f"filter {field} must be a nonempty string")
            if field == "relation":
                require(value in self.graph["relation_defs"], f"unknown predicate: {value}")
            elif field == "source_id":
                require(value in self.graph["sources"], f"unknown source: {value}")
            elif field == "voice":
                require(value in VOICES, f"unknown voice: {value}")
            elif field == "polarity":
                require(value in POLARITIES, f"unknown polarity: {value}")

    def parameters(self, item):
        mode = item.get("type", item.get("mode")) if self.modern else item.get("mode")
        require(isinstance(mode, str) and mode in PARAMETERS, f"unknown query mode: {mode}")
        meta_fields = {"id", "question", "mode", "description", "notes"}
        if self.modern:
            require(item.get("mode", mode) == mode, "query type and mode disagree")
            meta_fields.add("type")
        raw = {key: value for key, value in item.items() if key not in meta_fields}
        require(raw.keys() <= PARAMETERS[mode], "query contains parameters unsupported by its mode")
        args = dict(raw)
        for field in args.keys() - {"filter", "sources", "directed", "max_depth", "relations"}:
            require(nonempty(args[field]), f"{field} must be a nonempty string")
        if self.modern and mode == "neighbors":
            args.setdefault("direction", "both")
        for field in {"search_nodes": ("text",), "neighbors": ("node", "direction"),
                      "paths": ("from", "to"), "path2": ("from", "relations")}.get(mode, ()):
            require(field in args, f"missing {field}")
        if mode == "neighbors":
            require(args["direction"] in {"in", "out", "both"}, "direction must be in, out or both")
        if mode == "paths":
            args.setdefault("max_depth", 3)
            args.setdefault("directed", True)
            require(type(args["max_depth"]) is int and 1 <= args["max_depth"] <= 8, "max_depth must be 1–8")
            require(type(args["directed"]) is bool, "directed must be boolean")
        if mode in {"edges", "compare"}:
            args.setdefault("filter", {})
            self.validate_filter(args["filter"])
        if mode == "compare":
            values = args.get("sources")
            require(isinstance(values, list) and all(nonempty(value) for value in values)
                    and len(set(values)) >= 2 and set(values) <= self.graph["sources"].keys(),
                    "compare needs at least two known independent sources")
            args["sources"] = sorted(set(values))
            require("source_id" not in args["filter"] or args["filter"]["source_id"] in args["sources"],
                    "compare filter source must be one of the requested sources")
        if mode == "path2":
            values = args["relations"]
            require(isinstance(values, list) and len(values) == 2 and
                    all(nonempty(key) and key in self.graph["relation_defs"] for key in values),
                    "path2 needs two known ordered predicates")
        if mode == "find_relations":
            require(bool(args), "find_relations needs at least one filter")
            require("claim_mode" not in args or args["claim_mode"] in CLAIM_MODES, "unknown claim_mode")
        if "source_id" in args:
            require(args["source_id"] in self.graph["sources"], "unknown source")
        if "predicate" in args:
            require(args["predicate"] in self.graph["relation_defs"], "unknown predicate")
        if "decision" in args:
            if self.modern:
                args["decision"] = ALIGN.get(args["decision"], args["decision"])
            require(args["decision"] in DECISIONS, "unknown alignment decision")
        if "node_type" in args:
            possibilities = set(self.graph.get("node_types", KINDS))
            require(args["node_type"] in possibilities, "unknown node type")
        return mode, args, {"mode": mode, **raw}

    def signature(self, mode, args):
        def canonicalize(parameters):
            signature = {}
            for key, value in parameters.items():
                if key == "filter":
                    signature[key] = canonicalize(value)
                elif key in {"from", "to", "node", "incident"} and isinstance(value, str):
                    matches = self.lookup(value, parameters.get("source_id"))
                    signature[key] = matches[0] if len(matches) == 1 else folded(value)
                elif key == "text":
                    signature[key] = folded(value)
                elif key == "claim_mode":
                    signature[key] = CLAIM_MODES[value]
                else:
                    signature[key] = value
            return signature
        return json_bytes({"mode": mode, **canonicalize(args)})

    def execute(self, item):
        require(nonempty(item.get("question")), "query needs a readable question")
        mode, args, expression = self.parameters(item)
        source = args.get("source_id")
        predicate = args.get("predicate")
        node_ids, edge_ids, result_data = set(), set(), {}
        limitations = []
        status = "answered"
        ambiguities = {}

        def anchor(value, field, selection=source):
            matches = self.lookup(value, selection)
            if len(matches) > 1:
                ambiguities[field] = matches
                node_ids.update(matches)
            elif matches:
                node_ids.add(matches[0])
                return matches[0]
            else:
                limitations.append(f"{field} has no indexed match for {value!r} in the selected scope.")
            return None

        def edge_filter(filters, selection=None):
            resolved = {}
            for key, value in filters.items():
                if key in {"from", "to", "incident"}:
                    actual = anchor(value, key, selection or filters.get("source_id"))
                    if actual is None:
                        return []
                    resolved[key] = actual
                else:
                    resolved[key] = value
            for edge in self.by_source[selection] if selection else self.edges.values():
                if ("incident" not in resolved or resolved["incident"] in {edge["from"], edge["to"]}) and (
                        "qualifiers" not in resolved or match_fields(edge["qualifiers"], resolved["qualifiers"])) and (
                        match_fields(edge, {key: value for key, value in resolved.items()
                                            if key not in {"incident", "qualifiers"}})):
                    yield edge

        def allowed(edge):
            return (not source or source == edge["source_id"]) and (not predicate or predicate == edge["relation"])

        if mode == "search_nodes":
            term = folded(args["text"])
            node_ids.update(key for key, node in self.nodes.items()
                            if (not source or source in node["source_ids"])
                            and ("node_type" not in args or args["node_type"] == node["kind"])
                            and any(term in folded(name) for name in [*node["member_ids"], node["label"], *node["aliases"]]))
            hit = bool(node_ids)
        elif mode == "neighbors":
            key = anchor(args["node"], "node")
            if key:
                for direction, neighbors in (("out", self.outgoing), ("in", self.incoming)):
                    if args["direction"] in {direction, "both"}:
                        edge_ids.update(edge["id"] for edge in neighbors[key] if allowed(edge))
            hit = bool(edge_ids)
        elif mode == "paths":
            start, finish = anchor(args["from"], "from"), anchor(args["to"], "to")
            found, truncated = self.paths(start, finish, args, allowed) if start and finish else ([], False)
            result_data["paths"] = found
            edge_ids.update(key for path in found for key in path["edge_ids"])
            if truncated:
                status = "partial"
                limitations.append(f"Stopped after up to {PATH_LIMIT} paths or {EXPANSION_LIMIT} edge visits.")
            limitations.append("Paths show graph connectivity and preserve each edge's direction and attribution.")
            hit = bool(found)
        elif mode == "path2":
            start = anchor(args["from"], "from")
            finish = anchor(args["to"], "to") if "to" in args else None
            found = self.path2(start, finish, args) if start and ("to" not in args or finish) else []
            result_data["paths"] = found[:PATH_LIMIT]
            for path in result_data["paths"]:
                edge_ids.update(path["edge_ids"])
                edge_ids.update(path["supporting_edge_ids"])
            if len(found) > PATH_LIMIT:
                status = "partial"
                limitations.append(f"Displayed the first {PATH_LIMIT} evidence paths.")
            hit = bool(found)
        elif mode == "find_relations":
            for edge in self.edges.values():
                claim = CLAIM_MODES.get(args.get("claim_mode"))
                if not allowed(edge) or claim and edge.get(claim[0]) != claim[1]:
                    continue
                if "text" in args:
                    haystack = [edge["id"], edge["relation"], self.nodes[edge["from"]]["label"],
                                self.nodes[edge["to"]]["label"], json_bytes(edge["qualifiers"]).decode()]
                    if self.modern:
                        haystack.extend(edge[key] for key in ("from", "to", "local_from", "local_to"))
                    if not any(folded(args["text"]) in folded(value) for value in haystack):
                        continue
                edge_ids.add(edge["id"])
            hit = bool(edge_ids)
        elif mode == "edges":
            edge_ids.update(edge["id"] for edge in edge_filter(args["filter"]))
            hit = bool(edge_ids)
        elif mode == "compare":
            groups = []
            for key in args["sources"]:
                matches = [edge["id"] for edge in edge_filter(args["filter"], key)]
                edge_ids.update(matches)
                coverage = self.graph["sources"][key]["status"]
                groups.append({"source_id": key, "edge_ids": matches, "material_status": coverage})
                if not matches:
                    limitations.append(f"{key} has no matching extracted assertions with this filter ({coverage}).")
            result_data["groups"] = groups
            if edge_ids and any(not group["edge_ids"] for group in groups):
                status = "partial"
            hit = bool(edge_ids)
        else:
            node = anchor(args["node"], "node") if "node" in args else None
            decisions = [entry for entry in self.graph["alignments"]
                         if ("decision" not in args or ALIGN.get(entry["decision"], entry["decision"]) == args["decision"])
                         and ("node" not in args or node in {entry["left_canonical"], entry["right_canonical"]})]
            result_data["alignments"] = decisions
            node_ids.update(entry[key] for entry in decisions for key in ("left_canonical", "right_canonical"))
            related = set(node_ids)
            conflicts = [entry for entry in self.graph["conflicts"]
                         if "node" not in args or related.intersection(entry["node_ids"])
                         or any({self.edges[key]["from"], self.edges[key]["to"]} & related
                                for key in entry["edge_ids"])]
            result_data["conflicts"] = conflicts
            edge_ids.update(key for conflict in conflicts for key in conflict["edge_ids"])
            node_ids.update(key for conflict in conflicts for key in conflict["node_ids"])
            hit = bool(decisions or conflicts)

        if ambiguities:
            status = "ambiguous"
            result_data["candidates"] = ambiguities
            limitations.append("Select a unique source-scoped canonical or local node ID.")
        elif not hit and status != "partial":
            status = "no_result"
            limitations.append("The applied filter has no matching evidence in the indexed graph.")
        node_ids.update(self.edges[key][end] for key in edge_ids for end in ("from", "to"))
        ordered_nodes, ordered_edges = sorted(node_ids), sorted(edge_ids)
        row = {"id": item["id"], "question": item["question"], "expression": expression,
               "executed": True, "status": status, "node_ids": ordered_nodes, "edge_ids": ordered_edges,
               "subgraph": {"nodes": [self.nodes[key] for key in ordered_nodes],
                            "edges": [self.edges[key] for key in ordered_edges]},
               "scope": source or sorted(self.graph["sources"]), "limitations": limitations, **result_data}
        if self.modern:
            matches = (result_data.get("paths", []) if mode in {"paths", "path2"} else
                       ordered_nodes if mode in {"search_nodes", "alignment"} or ambiguities else ordered_edges)
            row.update({"type": mode, "matches": matches, "uncertainty": limitations})
        return row, self.signature(mode, args)

    def paths(self, start, finish, args, allowed):
        if self.modern and start == finish:
            return [{"node_ids": [start], "edge_ids": []}], False
        queue = deque([([start], [])])
        found, visits = [], 0
        while queue:
            nodes, edges = queue.popleft()
            if nodes[-1] == finish and edges:
                found.append({"node_ids": nodes, "edge_ids": edges})
                if len(found) >= PATH_LIMIT:
                    return found, bool(queue)
                continue
            if len(edges) >= args["max_depth"]:
                continue
            last = nodes[-1]
            steps = [(edge, edge["to"]) for edge in self.outgoing[last]]
            if not args["directed"]:
                steps.extend((edge, edge["from"]) for edge in self.incoming[last])
            for edge, neighbor in steps:
                visits += 1
                if visits > EXPANSION_LIMIT:
                    return found, True
                if neighbor not in nodes and allowed(edge):
                    queue.append((nodes + [neighbor], edges + [edge["id"]]))
        return found, False

    def path2(self, start, finish, args):
        first, second = args["relations"]

        def own(edge):
            return edge["voice"] == "own" and edge["polarity"] == "affirmed"

        found = []
        for a in self.outgoing[start]:
            if not own(a) or a["relation"] != first or args.get("source_id", a["source_id"]) != a["source_id"]:
                continue
            for b in self.outgoing[a["to"]]:
                if not own(b) or b["relation"] != second or a["source_id"] != b["source_id"] or (
                        a["local_to"] != b["local_from"] or finish and finish != b["to"] or
                        not qualifiers_compatible(a, b)):
                    continue
                support = []
                if second == "has_value":
                    support = [edge["id"] for edge in self.outgoing[start]
                               if own(edge) and edge["relation"] == "reports"
                               and edge["local_from"] == a["local_from"] and edge["local_to"] == b["local_to"]
                               and qualifiers_compatible(a, b, edge)]
                    if not support:
                        continue
                found.append({"node_ids": [a["from"], a["to"], b["to"]], "edge_ids": [a["id"], b["id"]],
                              "supporting_edge_ids": support})
                if len(found) > PATH_LIMIT:
                    return found
        return found


def read_responses(values, rows, status, diagnostics):
    answers, mapped = [], set()
    for number, item in records({"responses": values}, "responses", diagnostics, False):
        question, answer, linked = item.get("question"), item.get("answer"), item.get("query_ids")
        try:
            require(nonempty(question) and nonempty(answer), "response needs its original question and a written answer")
            origin = item.get("original_question", question)
            require(nonempty(origin), "original_question must refer to task wording")
            require(folded(origin) not in mapped, "one response is required per original question")
            require(isinstance(linked, list) and all(nonempty(key) and key in rows for key in linked)
                    and len(set(linked)) == len(linked), "query_ids must refer to actual executed queries")
            require(linked or status == "partial", "a complete answer needs an executed query")
            require(answer.strip() not in rows and not all(key == answer.strip() for key in linked or [""]),
                    "an ID is not a scientific answer")
            mapped.add(folded(origin))
            answers.append(item)
        except (Invalid, TypeError) as error:
            diagnostics.error(f"responses/{number}", error, item.get("id"))
    return answers, mapped


def execute_all(graph, draft, questions, diagnostics):
    runner = QueryRunner(graph)
    rows, signatures = {}, set()
    planned = list(records(draft, "queries", diagnostics))
    if runner.modern:
        for number, item in planned:
            try:
                require(nonempty(item.get("question")), "query needs a readable question")
                mode, args, _ = runner.parameters(item)
                signature = runner.signature(mode, args)
                require(signature not in signatures, "duplicate effective query expression")
                signatures.add(signature)
            except (Invalid, TypeError) as error:
                diagnostics.error(f"queries/{number}", error, item["id"])
        if len(signatures) < 3:
            diagnostics.error("queries", "a verified graph needs at least three distinct executed queries")
        known_ids = {item["id"]: item for _, item in planned}
        answers, mapped = read_responses(draft.get("responses", []), known_ids, graph["status"], diagnostics)
        missing = [question for question in questions if folded(question) not in mapped]
        if graph["status"] == "success" and "responses" in draft:
            if missing or not answers:
                diagnostics.error("responses", f"original questions missing written answers: {missing}")
            if len({key for answer in answers for key in answer["query_ids"]}) < 3:
                diagnostics.error("responses", "at least three distinct executions must support the original answers")
        if diagnostics.errors:
            return ({"case_id": graph["case_id"], "queries": []},
                    {"case_id": graph["case_id"], "responses": [], "unanswered_questions": questions})
        signatures.clear()
    for number, item in planned:
        try:
            row, signature = runner.execute(item)
            if signature in signatures:
                diagnostics.error(f"queries/{number}", "duplicate effective query expression", row["id"])
            signatures.add(signature)
            rows[row["id"]] = row
        except (Invalid, TypeError) as error:
            diagnostics.error(f"queries/{number}", error, item["id"])

    if not runner.modern:
        answers, mapped = read_responses(draft.get("responses", []), rows, graph["status"], diagnostics)
        missing = [question for question in questions if folded(question) not in mapped]
    if graph["status"] == "success" and not runner.modern:
        if len(signatures) < 3:
            diagnostics.error("queries", "success needs at least three distinct executed query expressions")
        if missing or not answers:
            diagnostics.error("responses", f"original questions missing written answers: {missing}")
        used = {key for answer in answers for key in answer["query_ids"]}
        if len(used) < 3:
            diagnostics.error("responses", "at least three distinct executions must support the original answers")
    elif graph["status"] == "partial" and missing:
        diagnostics.warn("responses", f"partial draft has yet to answer: {missing}")
    for row in rows.values():
        attached = [answer for answer in answers if row["id"] in answer["query_ids"]]
        row["responses"] = attached
        if attached:
            row["answer"] = "\n".join(answer["answer"] for answer in attached)
    return ({"case_id": graph["case_id"], "queries": list(rows.values())},
            {"case_id": graph["case_id"], "responses": answers, "unanswered_questions": missing})
