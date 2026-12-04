"""Resume, audit and deliver an Agent's translations against a frozen inventory."""

import argparse
import os
import sys
from contextlib import contextmanager
from pathlib import Path

from common import json_text, nonempty, read_json, require, validate_glossary, validate_inventory, write_json
from result_contract import build, mapping, schema_for
from review import audit, validate_record, write_review
from term_review import matches


@contextmanager
def writer_lock(work):
    work.mkdir(parents=True, exist_ok=True)
    lock = work / ".writer.lock"
    try:
        stream = lock.open("x", encoding="ascii")
    except FileExistsError as exc:
        raise ValueError(f"Work directory is locked: {lock}. Remove it only after confirming its owner exited.") from exc
    try:
        with stream:
            stream.write(f"{os.getpid()}\n")
        yield
    finally:
        lock.unlink(missing_ok=True)


def settings(args, state):
    for field in ("adapter", "sources", "uncertainties"):
        path = getattr(args, field, None)
        if path is None:
            continue
        value = read_json(path)
        if field == "adapter":
            mapping(value)
        else:
            require(isinstance(value, list), f"{field} must be an array")
        if state.get(field) != value:
            state[field] = value
            state["confirmed"] = False


def initial(args, output):
    inventory = validate_inventory(read_json(args.inventory))
    case = read_json(args.case)
    schema_for(case)
    glossary = validate_glossary(read_json(args.glossary) if args.glossary else [],
                                 {block["id"] for block in inventory["blocks"]})
    source = inventory.get("source_file")
    return {"version": 1, "output": str(output), "case": case, "inventory": inventory,
            "glossary": glossary, "records": {}, "changes": [], "adapter": {},
            "sources": [{"file": source}] if nonempty(source) else [], "uncertainties": [], "confirmed": False}


def inspect(state):
    inventory = state["inventory"]
    records = state["records"]
    return audit(inventory, [records[block["id"]] for block in inventory["blocks"] if block["id"] in records],
                 state["glossary"])


def audit_ok(state, report):
    return bool(state["confirmed"] and report["blocks"] and
                not report["unresolved_count"] and not report["inventory_warnings"])


def prepare_result(state, report, alignment):
    complete = audit_ok(state, report)
    arguments = (state["case"], state["adapter"], alignment, report, state["sources"],
                 state["uncertainties"], state["changes"])
    candidate, check = build(*arguments, complete, state["confirmed"])
    result = candidate if check["valid"] else None
    if complete and not check["valid"]:
        fallback, partial_check = build(*arguments, False, state["confirmed"])
        if partial_check["valid"]:
            result = fallback
        check["partial_fallback_written"] = partial_check["valid"]
    check["complete"] = complete and check["valid"]
    return candidate, check, result


def refresh_files(work, output, report, alignment, prepared):
    candidate, check, result = prepared
    candidate_path = work / "result.candidate.json"
    write_json(candidate_path, candidate)
    write_review(work, report, alignment)
    published = output / "result.json"
    if result is not None:
        write_json(published, result)
    check.update(candidate=str(candidate_path), result=str(published),
                 candidate_written=check["valid"], result_available=published.is_file(),
                 previous_result_retained=result is None and published.is_file(),
                 pending_ids=sorted({item["id"] for item in report["issues"]
                                     if item["id"] is not None and "resolution" not in item}))
    write_json(work / "contract-check.json", check)
    print(json_text(check), end="")
    return check["complete"]


def next_batch(state, size):
    require(size > 0, "--size must be positive")
    report, rows = inspect(state)
    problems = {}
    for item in report["issues"]:
        if "resolution" not in item:
            problems.setdefault(item["id"], []).append(item)
    priorities = {"pending": 0, "partial": 1, "translated": 2, "retained": 2}
    eligible = [index for index, row in enumerate(rows) if
                row["status"] in priorities and (row["id"] in problems or row["status"] in ("pending", "partial"))]
    eligible.sort(key=lambda index: priorities[rows[index]["status"]])
    batch = []
    for index in eligible[:size]:
        row = rows[index]
        neighbors = [rows[pos] for pos in (index - 1, index + 1) if 0 <= pos < len(rows)]
        glossary = [term for term in state["glossary"] if not term.get("ids") or row["id"] in term["ids"]]
        batch.append({**row, "findings": problems.get(row["id"], []), "glossary": glossary,
                      "neighbors": [{key: neighbor[key] for key in ("id", "anchor", "source", "translation")}
                                    for neighbor in neighbors]})
    return {"case_id": state["case"]["case_id"], "batch": batch, "remaining": len(eligible),
            "unreadable": [{"id": row["id"], "anchor": row["anchor"], "note": row["note"]}
                           for row in rows if row["status"] == "unreadable"],
            "inventory_warnings": report["inventory_warnings"]}


def apply_batch(state, incoming, reason):
    require(isinstance(incoming, list) and incoming, "Batch must be a nonempty array")
    blocks = {block["id"]: block for block in state["inventory"]["blocks"]}
    changes = []
    accepted = {}
    for raw in incoming:
        record = validate_record(raw)
        key = record["id"]
        require(key in blocks and key not in accepted, f"Unknown or duplicate batch id: {key}")
        record = validate_record(raw, blocks[key])
        accepted[key] = record
        before = state["records"].get(key)
        if before is not None and before != record:
            require(nonempty(reason), f"{key}: revising an accepted record requires --reason")
            changes.append({"kind": "translation", "id": key, "locator": blocks[key]["anchor"],
                            "before": before, "after": record, "reason": reason})
    if any(state["records"].get(key) != record for key, record in accepted.items()):
        state["confirmed"] = False
        state["records"].update(accepted)
        state["changes"].extend(changes)


def update_glossary(state, glossary, reason):
    require(nonempty(reason), "Glossary revision needs a reason")
    blocks = state["inventory"]["blocks"]
    validate_glossary(glossary, {item["id"] for item in blocks})
    old = state["glossary"]
    if old == glossary:
        return
    changed = [term for term in old if term not in glossary] + [term for term in glossary if term not in old]
    affected = [{"id": block["id"], "locator": block["anchor"]} for block in blocks
                if block["id"] in state["records"] and any(
                    (not term.get("ids") or block["id"] in term["ids"]) and
                    matches(block["source"], [term["source"]], term.get("case_sensitive", False))
                    for term in changed)]
    state["changes"].append({"kind": "glossary", "reason": reason, "before": old,
                             "after": glossary, "affected": affected})
    state["glossary"], state["confirmed"] = glossary, False


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--work", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    commands = cli.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start")
    start.add_argument("--case", required=True, type=Path)
    start.add_argument("--inventory", required=True, type=Path)
    start.add_argument("--glossary", type=Path)
    following = commands.add_parser("next")
    following.add_argument("--size", type=int, default=6)
    apply = commands.add_parser("apply")
    apply.add_argument("batch", type=Path)
    apply.add_argument("--reason")
    glossary = commands.add_parser("glossary")
    glossary.add_argument("terms", type=Path)
    glossary.add_argument("--reason", required=True)
    refresh = commands.add_parser("refresh")
    finish = commands.add_parser("finish")
    finish.add_argument("--confirmed", action="store_true")
    for command in (start, refresh, finish):
        command.add_argument("--adapter", type=Path)
        command.add_argument("--sources", type=Path)
        if command is not start:
            command.add_argument("--uncertainties", type=Path)
    return cli


def run(args):
    work, output = args.work.resolve(), args.output.resolve()
    require(work != output, "Work and output require separate directories")
    checkpoint = work / "checkpoint.json"
    if args.command == "next":
        state = read_json(checkpoint)
        require(state["output"] == str(output), "Use the output directory frozen by start")
        print(json_text(next_batch(state, args.size)), end="")
        return 0
    with writer_lock(work):
        if args.command == "start":
            require(not checkpoint.exists(), "Checkpoint already exists. Use next or refresh to resume.")
            require(not (output / "result.json").exists(), "Output already contains result.json. Use a new directory.")
            state = initial(args, output)
        else:
            state = read_json(checkpoint)
            require(state["output"] == str(output), "Use the output directory frozen by start")
        settings(args, state)
        if args.command == "apply":
            apply_batch(state, read_json(args.batch), args.reason)
        elif args.command == "glossary":
            update_glossary(state, read_json(args.terms), args.reason)
        elif args.command == "finish":
            state["confirmed"] = args.confirmed
        report, alignment = inspect(state)
        # Validate mapping and inputs before replacing the checkpoint.
        prepared = prepare_result(state, report, alignment)
        write_json(checkpoint, state)
        complete = refresh_files(work, output, report, alignment, prepared)
    return 1 if args.command == "finish" and not complete else 0


def main():
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        return run(parser().parse_args())
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"workflow: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
