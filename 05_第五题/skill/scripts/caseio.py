"""Checkpoint or check a case result against the visible output contract."""
import argparse
import json
from pathlib import Path
import sys
from sources import pointer, read, require, save
from query import run

TYPES = {"object": dict, "array": list, "string": str, "number": (int, float),
         "integer": int, "boolean": bool, "null": type(None)}


PARTIAL = {"partial", "incomplete", "partial_success", "部分完成", "无法判断", "拒答", "failed", "undetermined", "refused"}


def check_schema(obj, schema, path, partial=False):
    if not isinstance(schema, dict):
        return
    types = schema.get("type", [])
    types = [types] if isinstance(types, str) else types
    if types and all(t in TYPES for t in types):
        require(any(isinstance(obj, TYPES[t]) and not (type(obj) is bool and t in {"integer", "number"})
                    for t in types), f"{path}: expected {types}")
    if "enum" in schema:
        require(obj in schema["enum"], f"{path}: illegal enum value")
    if isinstance(obj, list):
        require(partial or len(obj) >= schema.get("minItems", 0), f"{path}: too few items")
        for i, item in enumerate(obj):
            check_schema(item, schema.get("items"), f"{path}[{i}]", partial)
    if isinstance(obj, dict):
        for k in schema.get("required", []):
            require(k in obj, f"{path}: missing {k}")
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False:
            require(not set(obj) - set(props), f"{path}: extra fields {set(obj) - set(props)}")
        for k in obj.keys() & props.keys():
            check_schema(obj[k], props[k], path + "." + k, partial)


def validate(case, result, fields, *, directory=None, query_pointer="/queries"):
    require(case["case_id"] == result.get("case_id"), "case_id mismatch")
    c = case.get("output_contract", {})
    partial = result.get("status") in PARTIAL
    if isinstance(c, dict) and ("properties" in c or "required" in c and "type" in c):
        check_schema(result, c, "result", partial)
    elif isinstance(c, list) and all(isinstance(k, str) for k in c):
        fields = [*fields, *c]
    elif isinstance(c, dict) and isinstance(c.get("required"), list):
        fields = [*fields, *c["required"]]
    else:
        require(fields, "For a descriptive/wrapped contract, pass --fields followed by its actual top-level result keys")
    require(all(k in result for k in fields), f"Missing contract keys: {[k for k in fields if k not in result]}")
    if partial:
        require(result.get("uncertainty") or result.get("reason"), "Partial result needs a reason")
        return True
    graph = None
    if directory is not None and (directory / "graph.json").is_file():
        graph = read(directory / "graph.json")
    if "graph" in result and isinstance(result["graph"], dict) and "nodes" in result["graph"]:
        if graph is not None:
            for k in graph.keys() & result["graph"].keys():
                require(result["graph"][k] == graph[k], f"Result graph differs from graph.json: {k}")
        else:
            graph = result["graph"]
    elif graph is not None:
        for k in ("nodes", "edges"):
            if k in result:
                require(result[k] == graph[k], f"Result differs from graph.json: {k}")
    if query_pointer == "/queries" and "queries" not in result and directory is not None:
        records = read(directory / "queries.json")
    else:
        records = pointer(result, query_pointer)
    require(isinstance(records, list) and len(records) >= 3, "Completed result needs at least three executed queries")
    specs, semantics, ids = [], set(), set()
    for q in records:
        spec = q.get("executed", {}) if isinstance(q, dict) else {}
        require(isinstance(spec, dict) and spec.get("mode") and spec.get("question")
                and q.get("question") == spec["question"] and q.get("id") == spec.get("id")
                and spec.get("id") and spec["id"] not in ids and "subgraph" in q,
                "Invalid or duplicate executed query")
        ids.add(spec["id"])
        semantics.add(json.dumps({k: v for k, v in spec.items() if k not in {"id", "question", "limit_note"}},
                                 ensure_ascii=False, sort_keys=True))
        specs.append(spec)
    require(len(semantics) >= 3, "Need three distinct executed query expressions")
    if directory is not None:
        require(graph is not None, "Completed result needs graph.json or an embedded graph for replay")
        for actual, replayed in zip(records, run(graph, specs)):
            require(all(actual.get(k) == v for k, v in replayed.items()), f"Query replay mismatch: {actual['id']}")
    return True


def checkpoint(case, fields, template=None):
    defaults = {"status": "partial", "nodes": [], "edges": [], "alignments": [], "coverage": {},
                "sources": [], "queries": [], "change_records": [],
                "uncertainty": ["材料索引与证据抽取尚未完成。"]}
    contract = case.get("output_contract", {})

    def empty(k, schema):
        typ = schema.get("type")
        if typ == "object" or k == "graph":
            return {key: empty(key, schema.get("properties", {}).get(key, {}))
                    for key in schema.get("required", ["nodes", "edges"] if k == "graph" else [])}
        allowed = typ if isinstance(typ, list) else [typ]
        if k in defaults and (not typ or any(isinstance(defaults[k], TYPES[t]) for t in allowed if t in TYPES)):
            return defaults[k]
        if "array" in allowed:
            return []
        if "string" in allowed:
            return ""
        return None

    schema = contract if isinstance(contract, dict) else {}
    required = contract if isinstance(contract, list) else schema.get("required", [])
    keys = set(required) | set(fields) | {"case_id", "status", "uncertainty"}
    obj = {k: empty(k, schema.get("properties", {}).get(k, {})) for k in sorted(keys)}
    if template:
        obj.update(template)
    obj["case_id"] = case["case_id"]
    return obj


def assemble(value, root):
    """Resolve explicit artifact references without copying long graph JSON through the model."""
    if isinstance(value, list):
        return [assemble(v, root) for v in value]
    if not isinstance(value, dict):
        return value
    if "$artifact" not in value:
        return {k: assemble(v, root) for k, v in value.items()}
    require(set(value) <= {"$artifact", "pointer", "answers"}, "Unknown artifact reference field")
    path = (root / value["$artifact"]).resolve()
    require(path.is_relative_to(root), f"Reference leaves artifact directory: {path}")
    data = pointer(read(path), value.get("pointer", ""))
    if "answers" in value:
        answers = value["answers"]
        require(isinstance(data, list) and isinstance(answers, dict)
                and {q["id"] for q in data} == set(answers), "Answer IDs must match executed query IDs")
        for q in data:
            require(isinstance(answers[q["id"]], str) and answers[q["id"]].strip(), "Empty answer")
            q["answer"] = answers[q["id"]]
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["start", "checkpoint", "assemble", "check"])
    p.add_argument("case")
    p.add_argument("result")
    p.add_argument("--fields", nargs="*", default=[])
    p.add_argument("--template")
    p.add_argument("--queries-at", default="/queries", help="JSON pointer to embedded executed queries")
    a = p.parse_args()
    case = read(a.case)
    directory = Path(a.result).resolve().parent
    opts = {"directory": directory, "query_pointer": a.queries_at}
    if a.action in {"start", "checkpoint"}:
        if Path(a.result).exists():
            obj = read(a.result)
            require(obj.get("case_id") == case["case_id"], "Existing result belongs to a different case")
            if a.action == "start" or obj.get("status") not in PARTIAL:
                print("existing checkpoint retained")
                return
            obj = {**checkpoint(case, a.fields), **obj}
        else:
            obj = checkpoint(case, a.fields)
        if a.action == "checkpoint" and (directory / "graph.json").exists():
            graph = read(directory / "graph.json")
            if "graph" in obj:
                obj["graph"] = graph
            for k in ("nodes", "edges", "alignments", "sources", "coverage"):
                if k in obj:
                    if k == "sources" and isinstance(obj[k], list):
                        obj[k] = [{"source_id": sid, **meta} for sid, meta in graph[k].items()]
                    else:
                        obj[k] = graph[k]
            if "queries" in obj and (directory / "queries.json").is_file():
                obj["queries"] = read(directory / "queries.json")
            obj["uncertainty"] = ["已保存可核查的图谱，任务问题、剩余材料及最终查询仍需核对。"]
        if a.template:
            obj.update(assemble(read(a.template), directory))
        require(obj.get("status") in PARTIAL, "Checkpoint requires an incomplete status")
        validate(case, obj, a.fields, **opts)
        save(a.result, obj)
    elif a.action == "assemble":
        require(a.template, "Pass --template pointing to the case-specific result layout")
        result = assemble(read(a.template), Path(a.result).resolve().parent)
        result.setdefault("case_id", case["case_id"])
        validate(case, result, a.fields, **opts)
        save(a.result, result)
        print("assembled", a.result)
    else:
        result = read(a.result)
        validate(case, result, a.fields, **opts)
        print("partial checkpoint; completion requirements pending" if result.get("status") in PARTIAL
              else "completed result checked; graph queries replayed")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, TypeError, OSError) as exc:
        sys.exit(f"case: {type(exc).__name__}: {exc}")
