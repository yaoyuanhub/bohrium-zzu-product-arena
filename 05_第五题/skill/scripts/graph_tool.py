"""Index inputs, build a candidate, or independently check and publish the result."""
import argparse
import json
import os
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

from caseio import (artifact_data, final_check, graph_markdown, graphml, materialize,
                    query_markdown, same_json)
from common import Invalid, atomic_write, decode_json, digest, file_digest, json_bytes, read_json, write_json
from graph import Diagnostics, compile_graph, require
from intake import current_index, save_index
from query import execute_all

BAD_INPUT = (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, ET.ParseError)
SUPPORT = ("candidate.json", "material-index.json", "settings.json")
REPORTS = ("validation.json", "final-validation.json")
EXPORTS = ("graph.md", "query-results.md", "graph.graphml")
ESSENTIAL = ("result.json", "graph.json", "query-results.json", "answers.json", *SUPPORT, *REPORTS, *EXPORTS)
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
                            "settings.json": json_bytes(settings)})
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


def load_snapshot(output):
    root = output / "result.json"
    result = root.read_bytes()
    folder = output / "evidence" / digest(result)
    verification = read_json(folder / "verification.json")
    require(verification["result_sha256"] == digest(result), "snapshot's result fingerprint disagrees with root")
    require(set(ESSENTIAL) <= verification["files"].keys(), "verification omits required artifacts")
    for name, sha in verification["files"].items():
        require(Path(name).name == name and file_digest(folder / name) == sha,
                f"evidence fingerprint mismatch for {name}")
    require((folder / "result.json").read_bytes() == result, "snapshot's result bytes differ from root")
    for name, sha in verification.get("root_files", {}).items():
        require(Path(name).name == name and file_digest(output / name) == sha,
                f"root attachment fingerprint mismatch for {name}")
    return result, folder, verification


@contextmanager
def publish_lock(output):
    output.mkdir(parents=True, exist_ok=True)
    lock_file = output / ".publish.lock"
    with lock_file.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0, os.SEEK_END)
            if stream.tell() == 0:
                stream.write(b"\0")
                stream.flush()
            deadline = time.monotonic() + 20
            while True:
                try:
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as error:
                    if time.monotonic() >= deadline:
                        raise Invalid("timed out waiting for the output lock") from error
                    time.sleep(0.05)
            try:
                yield
            finally:
                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream, fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


def root_attachments(case, files):
    declared = case.get("root_artifacts", {})
    require(isinstance(declared, dict), "root_artifacts must map root names to generated files")
    attachments = {}
    for name, value in declared.items():
        require(Path(name).name == name and name not in {"result.json", "verification.json", "evidence",
                                                         ".publish.lock"} and not name.startswith("."),
                f"invalid root attachment name: {name}")
        require(isinstance(value, str) and value in EXPORTS, f"unknown generated root attachment: {value}")
        attachments[name] = files[value]
    return attachments


def publish(output, case, index, files, report):
    result = files["result.json"]
    sha = digest(result)
    evidence_root = output / "evidence"
    snapshot = evidence_root / sha
    root_files = root_attachments(case, files)
    verification = {"case_id": case["case_id"], "status": report["status"], "result_sha256": sha,
                    "case_sha256": index["case_sha256"], "task_sha256": index["task_sha256"],
                    "query_count": report["query_count"], "response_count": report["response_count"],
                    "files": {name: digest(data) for name, data in files.items()},
                    "root_files": {name: digest(data) for name, data in root_files.items()}}
    contents = {**files, "verification.json": json_bytes(verification)}
    with publish_lock(output):
        if (output / "result.json").is_file():
            _, _, prior = load_snapshot(output)
            require(prior["case_id"] == case["case_id"], "output folder already belongs to a different case")
            require(not (prior["status"] == "success" and report["status"] != "success"),
                    "a partial candidate cannot replace a published success")
        for name, data in root_files.items():
            path = output / name
            if path.exists():
                require(path.is_file() and path.read_bytes() == data,
                        f"root attachment {name} would change; use a new output directory for atomic publication")
        evidence_root.mkdir(exist_ok=True)
        if snapshot.exists():
            require(all((snapshot / name).is_file() and (snapshot / name).read_bytes() == data
                        for name, data in contents.items()) and
                    {path.name for path in snapshot.iterdir()} == contents.keys(),
                    "result digest already points to a different evidence set")
        else:
            with tempfile.TemporaryDirectory(dir=evidence_root, prefix=".staging-") as temp:
                staging = Path(temp) / "snapshot"
                staging.mkdir()
                for name, data in contents.items():
                    atomic_write(staging / name, data)
                os.replace(staging, snapshot)
        for name, data in root_files.items():
            if not (output / name).exists():
                atomic_write(output / name, data)
        atomic_write(output / "result.json", result)


def check(args):
    report = {"valid": False, "errors": [], "warnings": [], "checked_fields": {}}
    snapshot_info = None
    output_dir = Path(args.output).resolve() if args.output else None
    try:
        if args.replay:
            require(not args.publish_to, "replay is read-only")
            root_result, folder, snapshot_info = load_snapshot(Path(args.replay).resolve())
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
        errors, warnings, checks = final_check(case, result, graph, queries, answers, settings)
        report.update({"case_id": graph["case_id"], "status": graph["status"], "warnings": warnings,
                       "query_count": len(queries["queries"]), "response_count": len(answers["responses"]),
                       "checked_fields": checks})
        report["errors"].extend(errors)
        checked = {**rebuilt, "candidate.json": json_bytes(candidate), "material-index.json": json_bytes(index),
                   "settings.json": json_bytes(settings)}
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
        if not report["errors"]:
            report["valid"] = True
            actual["final-validation.json"] = json_bytes(report)
            if snapshot_info:
                require((folder / "final-validation.json").read_bytes() == actual["final-validation.json"],
                        "snapshot final-validation differs from replay")
            if args.publish_to:
                publish(Path(args.publish_to).resolve(), case, index, actual, report)
    except BAD_INPUT as error:
        report["valid"] = False
        report["errors"].append(str(error))
    if output_dir:
        write_json(output_dir, report)
    else:
        print(json.dumps(report, ensure_ascii=True))
    return 0 if report["valid"] else 3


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
