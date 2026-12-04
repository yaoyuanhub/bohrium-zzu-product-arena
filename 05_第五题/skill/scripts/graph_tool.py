"""Index inputs, build a candidate, or independently check and publish the result."""
import argparse
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from caseio import (artifact_data, final_check, graph_markdown, graphml, materialize,
                    query_markdown, same_json)
from common import Invalid, atomic_write, decode_json, digest, file_digest, json_bytes, read_json, write_json
from graph import Diagnostics, compile_graph, require
from initial import inspect_initial, propose_initial, read_case_and_task
from intake import current_index, save_index
from publishing import SWITCH, load_snapshot, publish, root_bindings
from query import execute_all

BAD_INPUT = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ET.ParseError)
SETTING_KEYS = ("fields", "queries_at", "success_value", "partial_value")


def settings_of(args, baseline=None):
    result = dict(baseline or {})
    result.update({key: vars(args)[key] for key in SETTING_KEYS if vars(args).get(key) is not None})
    require(not result.get("success_value") or result.get("success_value") != result.get("partial_value"),
            "success and partial values must differ")
    return result


def build_contents(candidate, index, summary, previous, diagnostics):
    graph = compile_graph(candidate, index, diagnostics, previous)
    queries, answers = execute_all(graph, candidate, summary["questions"], diagnostics)
    artifacts = artifact_data(graph, queries, answers)
    result = None
    try:
        result = materialize(candidate["result_layout"], artifacts)
        require(isinstance(result, dict), "result_layout must produce a JSON object")
    except (Invalid, KeyError, TypeError) as error:
        diagnostics.error("result_layout", error)
    outputs = {name: json_bytes(value) for name, value in artifacts.items()}
    outputs.update({"result.json": json_bytes(result), "graph.md": graph_markdown(graph),
                    "query-results.md": query_markdown(queries), "graph.graphml": graphml(graph)})
    return outputs, graph, queries, answers


def build(args):
    folder = Path(args.output_dir).resolve()
    diagnostics = Diagnostics()
    report = {"valid": False, "errors": diagnostics.errors, "warnings": diagnostics.warnings}
    try:
        index_path = Path(args.index).resolve()
        index, summary = current_index(index_path, args.case)
        candidate = read_json(args.candidate)
        previous = read_json(args.previous_graph) if args.previous_graph else None
        settings = settings_of(args)
        outputs, graph, queries, answers = build_contents(candidate, index, summary, previous, diagnostics)
        report.update({"case_id": graph["case_id"], "status": graph["status"],
                       "node_count": len(graph["nodes"]), "edge_count": len(graph["edges"]),
                       "source_count": len(graph["sources"]), "query_count": len(queries["queries"]),
                       "response_count": len(answers["responses"]), "covered_source_ids": graph["coverage"]["source_ids"],
                       "query_statuses": {row["id"]: row["status"] for row in queries["queries"]}})
        if not diagnostics.errors:
            outputs.update({"candidate.json": json_bytes(candidate), "material-index.json": json_bytes(index),
                            "settings.json": json_bytes(settings), "intake-summary.json": json_bytes(summary)})
            if previous is not None:
                outputs["previous-graph.json"] = json_bytes(previous)
            report["files"] = {name: digest(data) for name, data in outputs.items()}
            for name, data in outputs.items():
                atomic_write(folder / name, data)
            report["valid"] = True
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
    return 0 if report["valid"] else 3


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
        index, summary = current_index(folder / "material-index.json", args.case)
        validation_path = folder / "validation.json" if args.replay else Path(args.validation)
        validation = read_json(validation_path)
        require(validation.get("valid") is True and not validation.get("errors"), "build validation did not pass")
        require(validation["case_id"] == index["case_id"], "validation is from a different case")
        candidate = read_json(folder / "candidate.json")
        previous_path = folder / "previous-graph.json"
        previous = read_json(previous_path) if "previous-graph.json" in validation["files"] else None
        diagnostics = Diagnostics()
        rebuilt, graph, queries, answers = build_contents(candidate, index, summary, previous, diagnostics)
        if diagnostics.errors:
            report["errors"].extend(diagnostics.errors)
        case = read_json(args.case)
        result = decode_json(root_result)
        legacy = bool(snapshot_info and "format" not in snapshot_info)
        errors, warnings, checks = final_check(case, result, graph, queries, answers, settings, legacy=legacy)
        report.update({"case_id": graph["case_id"], "status": graph["status"], "warnings": warnings,
                       "query_count": len(queries["queries"]), "response_count": len(answers["responses"]),
                       "checked_fields": checks})
        report["errors"].extend(errors)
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
            expected_root_files = {name: digest(actual[key]) for name, key in root_bindings(case, actual).items()}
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
    parser.add_argument("--success-value")
    parser.add_argument("--partial-value")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    intake = commands.add_parser("index", help="discover and index original paragraphs")
    intake.add_argument("--input-dir", required=True)
    intake.add_argument("--output", required=True)
    for flag in ("manifest", "primary", "secondary", "aggregate", "mapping"):
        intake.add_argument(f"--{flag}")
    candidate = commands.add_parser("build", help="validate a fresh candidate and execute its queries")
    for flag in ("candidate", "index", "case", "output-dir"):
        candidate.add_argument(f"--{flag}", required=True)
    candidate.add_argument("--previous-graph")
    options(candidate)
    result = commands.add_parser("check-result", help="rebuild evidence and verify final output independently")
    result.add_argument("--case", required=True)
    for flag in ("result", "graph", "queries", "validation", "output", "publish-to", "replay"):
        result.add_argument(f"--{flag}")
    result.add_argument("--initialize", help="write a case-only partial checkpoint to this output directory")
    result.add_argument("--initial-layout", help="explicit case-only result JSON for an unusual contract")
    options(result)
    args = parser.parse_args()
    if args.command == "index":
        chosen = {key: vars(args)[key] for key in ("manifest", "primary", "secondary", "aggregate", "mapping")
                  if vars(args).get(key)}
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
    return build(args) if args.command == "build" else check(args)


if __name__ == "__main__":
    raise SystemExit(main())
