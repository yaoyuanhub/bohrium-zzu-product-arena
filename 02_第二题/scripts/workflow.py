"""Resume, audit and deliver an Agent's translations against a frozen inventory."""

import argparse
import os
import re
import sys
import time
from contextlib import contextmanager
from pathlib import Path

from common import json_text, nonempty, read_json, require, validate_glossary, write_json, write_text
from records import (digest, glossary_text, jsonl, load_inventory, load_terms, source_rows,
                     translation_rows, validate_range_notes)
from result_contract import build, mapping, schema_for
from review import audit, validate_record, write_review
from term_review import matches, relevant_terms, sentences, source_terms


EXPORTABLE = ("source_segments.jsonl", "translation.jsonl", "glossary.tsv", "bilingual.md", "qa_report.json")
WORD = re.compile(r"[\u3400-\u9fff\u3040-\u30ff\uac00-\ud7af]|[^\W_]+", re.UNICODE)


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
    for field in ("adapter", "sources", "uncertainties", "publish_artifacts"):
        path = getattr(args, field, None)
        if path is None:
            continue
        value = sorted(set(path)) if field == "publish_artifacts" else read_json(path)
        if field == "adapter":
            mapping(value)
        else:
            require(isinstance(value, list), f"{field} must be an array")
        if state.get(field) != value:
            state[field] = value
            state["confirmed"] = False


def initial(args, output):
    case = read_json(args.case)
    schema_for(case)
    now = time.monotonic()
    state = {"version": 2, "output": str(output), "case": case, "inventory": {"blocks": []}, "frozen": False,
             "glossary": load_terms(args.glossary) if args.glossary else [], "records": {}, "changes": [],
             "adapter": {}, "sources": [], "uncertainties": [], "confirmed": False, "publish_artifacts": [],
             "failure_reason": None,
             "clock": {"last": now, "elapsed": 0, "request_count": None}}
    if args.inventory:
        freeze(state, args.inventory, args.exclusions)
    else:
        require(args.exclusions is None, "Provide exclusions alongside an inventory")
    return state


def validate_terms_at_source(terms, inventory):
    blocks = {block["id"]: block for block in inventory["blocks"]}
    validate_glossary(terms, set(blocks))
    for term in terms:
        origin = term["source_segment_id"]
        if origin:
            require(term in relevant_terms(blocks[origin], [term]),
                    f"{term['term_id']}: original term or alias absent from origin segment {origin}")


def freeze(state, path, exclusions=None):
    require(not state["frozen"], "Inventory is already frozen")
    inventory = load_inventory(path)
    require(inventory["blocks"] or inventory.get("warnings"), "Inventory is empty")
    validate_terms_at_source(state["glossary"], inventory)
    validate_range_notes(read_json(exclusions) if exclusions else inventory.get("exclusions", []), inventory)
    source = inventory.get("source_file")
    if not state["sources"] and nonempty(source):
        state["sources"] = [{"file": source}]
    for exclusion in inventory["exclusions"]:
        state["changes"].append({"kind": "exclusion", **exclusion})
    state["inventory"], state["frozen"], state["confirmed"] = inventory, True, False


def measure_budget(state, request_count):
    clock = state["clock"]
    now = time.monotonic()
    elapsed = clock["elapsed"] + max(0, now - clock["last"])
    previous = clock["request_count"]
    if request_count is not None:
        require(request_count >= 0 and (previous is None or request_count >= previous),
                "--request-count must be a nondecreasing cumulative count from the harness")
    requests = previous if request_count is None else request_count
    if request_count is not None or now < clock["last"]:
        clock.update(last=now, elapsed=elapsed, request_count=requests)
    phase = "translate"
    if elapsed >= 820 or (requests is not None and requests >= 64):
        phase = "finalize"
    elif elapsed >= 600 or (requests is not None and requests >= 48):
        phase = "completion_priority"
    return {"elapsed_seconds_since_start": round(elapsed, 3), "request_count": requests,
            "request_count_status": ("observed" if request_count is not None else
                                     "unavailable" if requests is None else "last_observed"),
            "phase": phase, "inventory_frozen": state["frozen"],
            "inventory_target_exceeded": requests is not None and requests >= 8 and not state["frozen"]}


def inspect(state):
    inventory = state["inventory"]
    records = state["records"]
    return audit(inventory, [records[block["id"]] for block in inventory["blocks"] if block["id"] in records],
                 state["glossary"])


def audit_ok(state, report):
    return bool(state["confirmed"] and state["frozen"] and report["blocks"] and
                state["failure_reason"] is None and
                not report["unresolved_count"] and not report["inventory_warnings"])


def prepare_result(state, report, alignment):
    complete = audit_ok(state, report)
    notes = list(state["uncertainties"])
    if state["failure_reason"]:
        notes.append({"code": "failure", "note": state["failure_reason"]})
    arguments = (state["case"], state["adapter"], alignment, report, state["sources"],
                 notes, state["changes"])
    unreadable = bool(alignment and all(row["status"] == "unreadable" for row in alignment))
    empty_with_gap = state["frozen"] and not alignment and bool(report["inventory_warnings"])
    alternative = "unreadable" if unreadable or empty_with_gap else None
    if state["failure_reason"]:
        alternative = "failed"
    candidate, check = build(*arguments, complete, state["confirmed"], alternative=alternative)
    result = candidate if check["valid"] else None
    if (complete or alternative) and not check["valid"]:
        fallback, partial_check = build(*arguments, False, state["confirmed"])
        if partial_check["valid"]:
            result = fallback
        check["partial_fallback_written"] = partial_check["valid"]
    check["complete"] = complete and check["valid"]
    return candidate, check, result


def refresh_files(work, output, state, report, alignment, prepared, budget):
    candidate, check, result = prepared
    candidate_path = work / "result.candidate.json"
    write_json(candidate_path, candidate)
    source = jsonl(source_rows(state["inventory"]))
    glossary = glossary_text(state["glossary"])
    translations = jsonl(translation_rows(alignment))
    report["input_sha256"] = {"source_segments": digest(source), "glossary": digest(glossary),
                              "translation": digest(translations)}
    report["budget"] = budget
    report["change_records"] = state["changes"]
    write_text(work / "source_segments.jsonl", source)
    write_text(work / "glossary.tsv", glossary)
    write_json(work / "budget.json", budget)
    write_review(work, report, alignment, ledger=True)
    published = output / "result.json"
    # Expose the initial ledger even when a strict contract still needs a translation.
    # Once a result exists, retain its companions if the next candidate is invalid.
    if result is not None or (state["frozen"] and not published.exists()):
        for name in state["publish_artifacts"]:
            write_text(output / name, (work / name).read_text(encoding="utf-8"))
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


def next_batch(state, size, word_budget, budget):
    require(size > 0 and word_budget > 0, "--size and --word-budget must be positive")
    report, rows = inspect(state)
    problems = {}
    for item in report["issues"]:
        if "resolution" not in item:
            problems.setdefault(item["id"], []).append(item)
    priorities = {"untranslated": 0, "partial": 1, "translated": 2, "preserved": 2}
    eligible = [index for index, row in enumerate(rows) if
                row["status"] in priorities and row["id"] in problems]
    eligible.sort(key=lambda index: priorities[rows[index]["status"]])
    batch = []
    used = 0
    selected = [] if budget["phase"] == "finalize" else eligible[:size]
    for index in selected:
        row = rows[index]
        units = len(WORD.findall(row["source"]))
        if batch and used + units > word_budget:
            break
        previous = rows[index - 1] if index else None
        prior_sentences = sentences(previous["source"]) if previous else []
        context = {"segment_id": previous["id"], "text": prior_sentences[-1]} if prior_sentences else None
        glossary = relevant_terms(row, state["glossary"])
        batch.append({**row, "findings": problems.get(row["id"], []), "glossary": glossary,
                      "previous_sentence": context, "source_units": units})
        used += units
    return {"case_id": state["case"]["case_id"], "batch": batch, "remaining": len(eligible),
            "budget": budget, "source_units": used, "word_budget": word_budget,
            "over_word_budget": used > word_budget, "requires_freeze": not state["frozen"],
            "unreadable": [{"id": row["id"], "anchor": row["anchor"], "note": row["note"]}
                           for row in rows if row["status"] == "unreadable"],
            "inventory_warnings": report["inventory_warnings"]}


def apply_batch(state, incoming, reason):
    require(state["frozen"], "Freeze the verified inventory before applying a batch")
    require(isinstance(incoming, list) and incoming, "Batch must be a nonempty array")
    blocks = {block["id"]: block for block in state["inventory"]["blocks"]}
    changes = []
    accepted = {}
    for raw in incoming:
        record = validate_record(raw, for_apply=True)
        key = record["id"]
        require(key in blocks and key not in accepted, f"Unknown or duplicate batch id: {key}")
        record = validate_record(raw, blocks[key], for_apply=True)
        require(record["antecedent"] is None or record["antecedent"] in blocks,
                f"{key}: unknown antecedent in the frozen inventory")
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
    old = state["glossary"]
    previous_by_id = {item["term_id"]: item for item in old}
    for term in glossary:
        previous = previous_by_id.get(term["term_id"])
        if previous is None:
            for earlier in old:
                same = {label.casefold() for label in source_terms(term)} & {
                    label.casefold() for label in source_terms(earlier)}
                shared = not term["ids"] or not earlier["ids"] or set(term["ids"]) & set(earlier["ids"])
                require(not (same and shared), f"Keep {earlier['term_id']} for the existing glossary concept")
            continue
        retired = [*previous["retired_target_terms"], *term["retired_target_terms"]]
        if previous["target"] != term["target"]:
            retired.append(previous["target"])
        normalize = str if term["case_sensitive"] else str.casefold
        current = normalize(term["target"])
        term["retired_target_terms"] = list(dict.fromkeys(label for label in retired if normalize(label) != current))
        term["aliases"] = [label for label in term["aliases"] if normalize(label) not in {
            normalize(value) for value in term["retired_target_terms"]}]
    if state["frozen"]:
        validate_terms_at_source(glossary, state["inventory"])
    if old == glossary:
        return
    changed = [term for term in old if term not in glossary] + [term for term in glossary if term not in old]
    affected = [{"id": block["id"], "locator": block["anchor"]} for block in blocks
                if block["id"] in state["records"] and any(
                    (not term.get("ids") or block["id"] in term["ids"]) and
                    matches(block["source"], source_terms(term), term["case_sensitive"])
                    for term in changed)]
    state["changes"].append({"kind": "glossary", "reason": reason, "before": old,
                             "after": glossary, "affected": affected})
    state["glossary"], state["confirmed"] = glossary, False


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--work", required=True, type=Path)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--request-count", type=int)
    commands = cli.add_subparsers(dest="command", required=True)
    start = commands.add_parser("start")
    start.add_argument("--case", required=True, type=Path)
    start.add_argument("--inventory", type=Path)
    start.add_argument("--glossary", type=Path)
    start.add_argument("--exclusions", type=Path)
    freeze_command = commands.add_parser("freeze")
    freeze_command.add_argument("inventory", type=Path)
    freeze_command.add_argument("--exclusions", type=Path)
    following = commands.add_parser("next")
    following.add_argument("--size", type=int, default=6)
    following.add_argument("--word-budget", type=int, default=550)
    apply = commands.add_parser("apply")
    apply.add_argument("batch", type=Path)
    apply.add_argument("--reason")
    glossary = commands.add_parser("glossary")
    glossary.add_argument("terms", type=Path)
    glossary.add_argument("--reason", required=True)
    refresh = commands.add_parser("refresh")
    finish = commands.add_parser("finish")
    finish.add_argument("--confirmed", action="store_true")
    finish.add_argument("--failure-reason")
    for command in (start, refresh, finish):
        command.add_argument("--adapter", type=Path)
        command.add_argument("--sources", type=Path)
        command.add_argument("--publish-artifacts", nargs="*", choices=EXPORTABLE)
        if command is not start:
            command.add_argument("--uncertainties", type=Path)
    return cli


def run(args):
    work, output = args.work.resolve(), args.output.resolve()
    require(work != output, "Work and output require separate directories")
    checkpoint = work / "checkpoint.json"
    if args.command == "next" and args.request_count is None:
        state = read_json(checkpoint)
        require(state["output"] == str(output), "Use the output directory frozen by start")
        budget = measure_budget(state, None)
        print(json_text(next_batch(state, args.size, args.word_budget, budget)), end="")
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
        if args.command == "next":
            budget = measure_budget(state, args.request_count)
            packet = next_batch(state, args.size, args.word_budget, budget)
            write_json(checkpoint, state)
            write_json(work / "budget.json", budget)
            print(json_text(packet), end="")
            return 0
        if args.command == "freeze":
            freeze(state, args.inventory, args.exclusions)
        elif args.command == "apply":
            apply_batch(state, read_json(args.batch), args.reason)
        elif args.command == "glossary":
            update_glossary(state, load_terms(args.terms), args.reason)
        elif args.command == "finish":
            require(args.failure_reason is None or (nonempty(args.failure_reason) and not args.confirmed),
                    "Use --failure-reason for an observed failure, or --confirmed for final verification")
            state["failure_reason"] = args.failure_reason
            state["confirmed"] = args.confirmed
        budget = measure_budget(state, args.request_count)
        report, alignment = inspect(state)
        # Validate mapping and inputs before replacing the checkpoint.
        prepared = prepare_result(state, report, alignment)
        write_json(checkpoint, state)
        complete = refresh_files(work, output, state, report, alignment, prepared, budget)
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
