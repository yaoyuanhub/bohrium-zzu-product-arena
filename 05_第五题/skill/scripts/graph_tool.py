"""Index inputs, build a candidate, or independently check and publish the result."""
import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import basic_contract
import basic_graph
import basic_index
from caseio import (artifact_data, final_check, graph_markdown, graphml, materialize,
                    query_markdown, same_json)
from common import Invalid, atomic_write, decode_json, digest, folded, json_bytes, pointer_get, read_json, write_json
from graph import Diagnostics, compile_graph, require
from initial import inspect_initial, propose_initial, read_case_and_task
from intake import current_index, save_index
from publishing import SWITCH, load_snapshot, publish, root_bindings
from protocol import expose_graph, normalize
from query import execute_all, read_responses

BAD_INPUT = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ET.ParseError)
SETTING_KEYS = ("fields", "queries_at", "answers_at", "success_value", "partial_value")


def settings_of(args, baseline=None):
    result = dict(baseline or {})
    result.update({key: vars(args)[key] for key in SETTING_KEYS if vars(args).get(key) is not None})
    require(not result.get("success_value") or result.get("success_value") != result.get("partial_value"),
            "success and partial values must differ")
    return result


def build_contents(candidate, index, summary, previous, diagnostics, settings, modern, summaries=False):
    if modern:
        normalized, papers, kinds = normalize(candidate, index, summary, settings, diagnostics, summaries=summaries)
        graph = compile_graph(normalized, index, diagnostics, previous, modern=True, node_types=kinds, summaries=summaries)
        graph = expose_graph(graph, papers, index)
        graph["node_types"] = sorted(kinds)
        for field in ("alignments", "conflicts"):
            if not graph[field]:
                diagnostics.warn(field, "Review the original articles for this empty evidence category.")
        if diagnostics.errors:
            return {}, graph, {"queries": []}, {"responses": []}
        draft = normalized
    else:
        graph = compile_graph(candidate, index, diagnostics, previous)
        draft = candidate
    queries, answers = execute_all(graph, draft, summary["questions"], diagnostics)
    artifacts = artifact_data(graph, queries, answers)
    outputs = {name: json_bytes(value) for name, value in artifacts.items()}
    if "result_layout" in candidate or not modern:
        try:
            result = materialize(candidate["result_layout"], artifacts)
            require(isinstance(result, dict), "result_layout must produce a JSON object")
            outputs["result.json"] = json_bytes(result)
        except (Invalid, KeyError, TypeError) as error:
            diagnostics.error("result_layout", error)
    outputs.update({"graph.md": graph_markdown(graph),
                    "query-results.md": query_markdown(queries), "graph.graphml": graphml(graph)})
    return outputs, graph, queries, answers


def build(args):
    folder = Path(args.output_dir).resolve()
    diagnostics = Diagnostics()
    report = {"valid": False, "errors": diagnostics.errors, "warnings": diagnostics.warnings,
              "artifact_version": 4, "counts": {}, "executed_queries": 0, "source_ids_with_evidence": []}
    try:
        index_path = Path(args.index).resolve()
        index, summary = current_index(index_path, args.case)
        candidate = read_json(args.candidate)
        previous = read_json(args.previous_graph) if args.previous_graph else None
        settings = settings_of(args)
        outputs, graph, queries, answers = build_contents(candidate, index, summary, previous, diagnostics, settings,
                                                         True, summaries=True)
        report.update({"case_id": graph["case_id"], "status": graph["status"],
                       "node_count": len(graph["nodes"]), "edge_count": len(graph["edges"]),
                       "source_count": len(graph["sources"]), "query_count": len(queries["queries"]),
                       "response_count": len(answers["responses"]), "covered_source_ids": graph["coverage"]["source_ids"],
                       "query_statuses": {row["id"]: row["status"] for row in queries["queries"]}})
        report["counts"] = {"nodes": report["node_count"], "edges": report["edge_count"],
                            "sources": report["source_count"], "queries": report["query_count"] if not diagnostics.errors else 0,
                            "responses": report["response_count"]}
        if previous is not None:
            report["change_summary"] = {key: value for key, value in graph["changes"][0].items() if key.endswith("_ids")}
        if not diagnostics.errors:
            outputs.update({"candidate.json": json_bytes(candidate), "material-index.json": json_bytes(index),
                            "settings.json": json_bytes(settings), "intake-summary.json": json_bytes(summary)})
            if previous is not None:
                outputs["previous-graph.json"] = json_bytes(previous)
            report["files"] = {name: digest(data) for name, data in outputs.items()}
            for name, data in outputs.items():
                atomic_write(folder / name, data)
            report["valid"] = True
            report["executed_queries"] = len(queries["queries"])
            report["source_ids_with_evidence"] = sorted({source for node in graph["nodes"] for source in node["source_ids"]})
    except BAD_INPUT as error:
        diagnostics.error("build", error)
    write_json(folder / "validation.json", report)
    print(f'{folder / "validation.json"} | valid={report["valid"]}')
    return 0 if report["valid"] else 2


def report_result(args, report):
    if args.output:
        write_json(Path(args.output).resolve(), report)
    else:
        print(json.dumps(report, ensure_ascii=True))
    return 0 if report["valid"] else 2 if args.compat_exit_code else 3


def initialize(args):
    report = {"valid": False, "kind": "initial", "errors": [], "warnings": []}
    try:
        require(not any((args.replay, args.publish_to, args.result, args.graph, args.queries, args.validation)),
                "--initialize is a separate check-result action")
        case, facts = read_case_and_task(args.case)
        output = Path(args.initialize).resolve()
        present = (output / "result.json").exists() or (output / SWITCH).exists()
        current = load_snapshot(output, required=False) if present else None
        if current:
            _, _, prior = current
            require(prior["case_id"] == case["case_id"], "output folder already belongs to a different case")
            report.update({"valid": True, "action": "kept_existing", "case_id": case["case_id"],
                           "status": prior["status"], "active_kind": prior.get("kind", "verified")})
        else:
            settings = settings_of(args)
            initial = read_json(args.initial_layout) if args.initial_layout else propose_initial(case, settings)
            report = inspect_initial(case, initial, settings)
            if report["valid"]:
                files = {"result.json": json_bytes(initial), "settings.json": json_bytes(settings),
                         "initial-validation.json": json_bytes(report)}
                report["action"] = publish(output, case, facts, files, report, initial=True)
    except BAD_INPUT as error:
        report["valid"] = False
        report["errors"].append(str(error))
    return report_result(args, report)


def replay_initial(args, root_result, folder, snapshot):
    case, facts = read_case_and_task(args.case)
    require(case["case_id"] == snapshot["case_id"] and all(snapshot[key] == value for key, value in facts.items()),
            "initial result belongs to different case/task bytes")
    baseline = read_json(folder / "settings.json")
    require(snapshot["status"] == "partial" and snapshot["query_count"] == snapshot["response_count"] == 0
            and not snapshot["root_files"], "initial snapshot declares verified evidence")
    require(settings_of(args, baseline) == baseline, "initial replay settings differ from the published settings")
    report = inspect_initial(case, decode_json(root_result), baseline)
    require((folder / "initial-validation.json").read_bytes() == json_bytes(report),
            "initial validation differs from replay")
    return report


def response_records(value):
    if isinstance(value, dict):
        if {"question", "answer", "query_ids"} <= value.keys():
            yield value
        else:
            for child in value.values():
                yield from response_records(child)
    elif isinstance(value, list):
        for child in value:
            yield from response_records(child)


def delivered_answers(result, queries, answers, summary, graph, settings, errors):
    if answers["responses"] and not settings.get("answers_at"):
        return answers
    selection = pointer_get(result, settings["answers_at"]) if settings.get("answers_at") else result
    supplied = []
    for row in response_records(selection):
        if row not in supplied:
            supplied.append(row)
    by_id = {row["id"]: row for row in queries["queries"]}
    diagnostics = Diagnostics()
    rows, mapped = read_responses(supplied, by_id, graph["status"], diagnostics)
    errors.extend(diagnostics.errors)
    if answers["responses"] and any(row not in rows for row in answers["responses"]):
        errors.append("delivered written answers differ from the checked candidate")
    missing = [question for question in summary["questions"] if folded(question) not in mapped]
    used = {key for row in rows for key in row["query_ids"]}
    if graph["status"] == "success" and (missing or not rows or len(used) < 3):
        errors.append(f"completed responses must cover each original question and attach at least three queries: {missing}")
    return {"case_id": graph["case_id"], "responses": rows, "unanswered_questions": missing}


def check_visible_artifacts(result, graph, errors):
    """Validate the standard fields when the root is assembled outside build."""
    if not isinstance(result, dict):
        return
    for key in ("graph", "evidence_graph"):
        value = result.get(key)
        if isinstance(value, dict):
            for field in ("case_id", "nodes", "edges", "sources", "papers", "alignments", "conflicts"):
                if field in value and not same_json(value[field], graph[field]):
                    errors.append(f"{key}/{field}: does not describe this round's graph")
        elif value is not None and value != "graph.json":
            errors.append(f"{key}: expected the verified graph or its root file name")
    for key, source in (("uncertainty", "issues"), ("uncertainties", "uncertainties"),
                        ("changes", "changes"), ("change_records", "changes")):
        value = result.get(key)
        if isinstance(value, list) and all(isinstance(item, dict) for item in value) and not same_json(value, graph[source]):
            errors.append(f"{key}: does not match the same-round evidence record")


def check(args):
    if args.initialize:
        return initialize(args)
    report = {"valid": False, "errors": [], "warnings": [], "checked_fields": {}}
    snapshot_info = None
    try:
        require(not args.initial_layout, "--initial-layout requires --initialize")
        if args.publish_to and (Path(args.publish_to) / SWITCH).exists():
            load_snapshot(Path(args.publish_to).resolve(), required=False)
        if args.replay:
            require(not args.publish_to, "replay cannot publish a new candidate")
            root_result, folder, snapshot_info = load_snapshot(Path(args.replay).resolve())
            if snapshot_info.get("kind") == "initial":
                return report_result(args, replay_initial(args, root_result, folder, snapshot_info))
        else:
            require(args.result and args.graph and args.queries and args.validation,
                    "supply result, graph, queries and validation, or use --replay")
            folder = Path(args.validation).resolve().parent
            root_result = Path(args.result).read_bytes()
        graph_path = folder / "graph.json" if args.replay else Path(args.graph)
        query_path = folder / "query-results.json" if args.replay else Path(args.queries)
        baseline = read_json(folder / "settings.json")
        settings = settings_of(args, baseline)
        require(same_json(settings, baseline),
                "contract settings changed; apply the same settings to build and check-result")
        index, summary = current_index(folder / "material-index.json", args.case, input_dir=args.input_dir)
        validation_path = folder / "validation.json" if args.replay else Path(args.validation)
        validation = read_json(validation_path)
        artifact_version = validation.get("artifact_version")
        modern = artifact_version in {3, 4}
        require(validation.get("valid") is True and not validation.get("errors"), "build validation did not pass")
        require(validation["case_id"] == index["case_id"], "validation is from a different case")
        candidate = read_json(folder / "candidate.json")
        previous_path = folder / "previous-graph.json"
        previous = read_json(previous_path) if "previous-graph.json" in validation["files"] else None
        diagnostics = Diagnostics()
        rebuilt, graph, queries, answers = build_contents(candidate, index, summary, previous, diagnostics, settings,
                                                          modern, summaries=artifact_version == 4)
        if diagnostics.errors:
            report["errors"].extend(diagnostics.errors)
        case = read_json(args.case)
        result = decode_json(root_result)
        legacy = bool(snapshot_info and "format" not in snapshot_info)
        delivered = delivered_answers(result, queries, answers, summary, graph, settings, report["errors"]) if modern else answers
        if modern and "result_layout" not in candidate:
            check_visible_artifacts(result, graph, report["errors"])
        errors, warnings, checks = final_check(case, result, graph, queries, delivered, settings, legacy=legacy)
        report.update({"case_id": graph["case_id"], "status": graph["status"], "warnings": warnings,
                       "query_count": len(queries["queries"]), "response_count": len(delivered["responses"]),
                       "checked_fields": checks})
        report["errors"].extend(errors)
        if modern:
            report["executed_queries"] = len(queries["queries"])
            if len(queries["queries"]) < 3 or validation.get("executed_queries") != len(queries["queries"]):
                report["errors"].append("the checked result requires at least three actual executions with matching counts")
            calculated = {"nodes": len(graph["nodes"]), "edges": len(graph["edges"]),
                          "sources": len(graph["sources"]), "queries": len(queries["queries"]),
                          "responses": len(answers["responses"])}
            if validation.get("counts") != calculated:
                report["errors"].append("build validation counts disagree with this round")
            if validation.get("query_statuses") != {row["id"]: row["status"] for row in queries["queries"]}:
                report["errors"].append("build query statuses disagree with this round")
        checked = {**rebuilt, "candidate.json": json_bytes(candidate), "material-index.json": json_bytes(index),
                   "settings.json": json_bytes(settings)}
        if "intake-summary.json" in validation["files"]:
            checked["intake-summary.json"] = json_bytes(summary)
        if previous is not None:
            checked["previous-graph.json"] = json_bytes(previous)
        actual = {name: (folder / name).read_bytes() for name in checked}
        actual.update({"result.json": root_result, "graph.json": graph_path.read_bytes(),
                       "query-results.json": query_path.read_bytes()})
        for name, expected in checked.items():
            if actual[name] != expected or validation["files"].get(name) != digest(expected):
                report["errors"].append(f"{name}: bytes do not match this candidate's verified replay")
        actual["validation.json"] = validation_path.read_bytes()
        if snapshot_info:
            for key, value in (("case_id", index["case_id"]), ("case_sha256", index["case_sha256"]),
                               ("task_sha256", index["task_sha256"]), ("status", graph["status"]),
                               ("query_count", report["query_count"]), ("response_count", report["response_count"])):
                if snapshot_info[key] != value:
                    report["errors"].append(f"verification.json: {key} differs from the replay")
            actual["final-validation.json"] = (folder / "final-validation.json").read_bytes()
            expected_root_files = {name: digest(actual[key]) for name, key in
                                   root_bindings(case, actual, full=snapshot_info.get("format", 1) >= 3).items()}
            if snapshot_info["root_files"] != expected_root_files:
                report["errors"].append("verification.json: fixed root attachments differ from the case")
        if not report["errors"]:
            report["valid"] = True
            actual["final-validation.json"] = json_bytes(report)
            if snapshot_info:
                require((folder / "final-validation.json").read_bytes() == actual["final-validation.json"],
                        "snapshot final-validation differs from replay")
            if args.publish_to:
                actual.setdefault("intake-summary.json", json_bytes(summary))
                publish(Path(args.publish_to).resolve(), case, index, actual, report)
    except BAD_INPUT as error:
        report["valid"] = False
        report["errors"].append(str(error))
    return report_result(args, report)


def options(parser):
    parser.add_argument("--fields", nargs="+")
    parser.add_argument("--queries-at")
    parser.add_argument("--answers-at")
    parser.add_argument("--success-value")
    parser.add_argument("--partial-value")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    intake = commands.add_parser("index", help="discover and index original paragraphs")
    intake.add_argument("--input-dir", required=True)
    intake.add_argument("--output", required=True)
    intake.add_argument("--workflow", action="store_true", help="use case-aware, fingerprinted intake")
    for flag in ("manifest", "primary", "secondary", "aggregate", "mapping"):
        intake.add_argument(f"--{flag}")
    candidate = commands.add_parser("build", help="validate a fresh candidate and execute its queries")
    for flag in ("candidate", "index", "output-dir"):
        candidate.add_argument(f"--{flag}", required=True)
    candidate.add_argument("--case")
    candidate.add_argument("--previous-graph")
    candidate.add_argument("--workflow", action="store_true", help="use the case-aware index and verified workflow")
    options(candidate)
    result = commands.add_parser("check-result", help="rebuild evidence and verify final output independently")
    result.add_argument("--case", required=True)
    result.add_argument("--workflow", "--strict", dest="workflow", action="store_true",
                        help="independently replay the verified-workflow candidate and evidence")
    result.add_argument("--input-dir", help="check against relocated but byte-identical input files")
    result.add_argument("--compat-exit-code", action="store_true", help="map a check failure to exit status 2")
    for flag in ("result", "graph", "queries", "validation", "output", "publish-to", "replay"):
        result.add_argument(f"--{flag}")
    result.add_argument("--initialize", help="write a case-only partial checkpoint to this output directory")
    result.add_argument("--initial-layout", help="explicit case-only result JSON for an unusual contract")
    options(result)
    args = parser.parse_args()
    if args.command == "index":
        chosen = {key: vars(args)[key] for key in ("manifest", "primary", "secondary", "aggregate", "mapping")
                  if vars(args).get(key)}
        if not args.workflow and not chosen:
            try:
                return basic_index.run(args.input_dir, args.output)
            except BAD_INPUT as error:
                print(str(error), file=sys.stderr)
                return 2
        if "mapping" in chosen:
            chosen["mapping"] = str(Path(chosen["mapping"]).resolve())
        try:
            index = save_index(Path(args.input_dir), Path(args.output), chosen)
        except BAD_INPUT as error:
            failure = {"errors": [{"category": "input_error", "detail": str(error)}], "paragraphs": [],
                       "incomplete": True}
            output = Path(args.output)
            write_json(output, failure)
            write_json(output.with_name("intake-summary.json"), failure)
            sys.stderr.write(str(error) + "\n")
            return 2
        print(f'{len(index["paragraphs"])} paragraphs | incomplete={index["incomplete"]}')
        return 0 if index["paragraphs"] else 2
    if args.command == "build":
        if args.workflow:
            return build(args)
        try:
            metadata = read_json(args.index)
        except BAD_INPUT:
            return basic_graph.run(args)
        if isinstance(metadata, dict) and "input_dir" in metadata:
            return build(args)
        return basic_graph.run(args)
    workflow = (args.workflow or args.initialize or args.replay or args.publish_to or args.input_dir or
                args.initial_layout or any(vars(args).get(key) is not None for key in SETTING_KEYS))
    if workflow:
        return check(args)
    try:
        require(all((args.result, args.graph, args.queries, args.validation, args.output)),
                "default check-result requires case, result, graph, queries, validation and output")
        validation = read_json(args.validation)
        if isinstance(validation, dict) and "files" in validation and "covered_source_ids" in validation:
            return check(args)
        return basic_contract.run(args)
    except BAD_INPUT as error:
        print(str(error), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
