"""Inspect, stage, publish and independently verify citation-sync output."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import socket
import tempfile

from check_case import result as contract_result
from common import Problem, dump, inside, load, run, sha
from native import Manuscript
from workflow import case_data, inspect_case, materialize, normalize_plan, plan_files

MANIFEST = ".citation-sync-owned.json"


@contextmanager
def output_lock(out):
    out.mkdir(parents=True, exist_ok=True)
    path = out / ".citation-sync.lock"
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise Problem("Output is locked. If a previous process exited abnormally, confirm its PID is gone before removing the lock.") from exc
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump({"pid": os.getpid(), "host": socket.gethostname()}, stream)
        yield
    finally:
        path.unlink(missing_ok=True)


def files_in(directory):
    return [file.relative_to(directory).as_posix() for file in sorted(directory.rglob("*")) if file.is_file()]


def publish(out, stage, files):
    old = load(out / MANIFEST) if (out / MANIFEST).is_file() else {"files": []}
    previous = set(old["files"])
    for name in files:
        path = inside(out, name)
        if path.exists() and (name not in previous or not path.is_file()):
            raise Problem(f"Refusing to overwrite an unmanaged output: {name}")
    backup = stage / ".rollback"
    installed, stashed = [], []
    try:
        for name in sorted(previous, key=lambda x: (x != "result.json", x)):
            path = inside(out, name)
            if path.is_file():
                saved = inside(backup, name)
                saved.parent.mkdir(parents=True, exist_ok=True)
                path.replace(saved)
                stashed.append(name)
        for name in sorted(files, key=lambda x: (x == "result.json", x)):
            target = inside(out, name)
            target.parent.mkdir(parents=True, exist_ok=True)
            inside(stage, name).replace(target)
            installed.append(name)
        dump(stage / MANIFEST, {"files": sorted(files)})
        (stage / MANIFEST).replace(out / MANIFEST)
    except (OSError, ValueError):
        for name in installed:
            inside(out, name).unlink(missing_ok=True)
        for name in stashed:
            inside(backup, name).replace(inside(out, name))
        raise
    (out / ".citation-sync-failure.json").unlink(missing_ok=True)


def snapshot(case_path, root, stage, plan, work):
    inputs = stage / "audit" / "inputs"
    files = plan.get("files") or {}
    names = plan_files(plan) | set(files) | {case_path.name} | {spec["file"] for spec in plan.get("attachments", [])}
    fingerprints = {}
    for name in sorted(names):
        source = inside(root, name)
        finger = sha(source)
        if name in files and files[name] != finger:
            raise Problem(f"Input changed before snapshot: {name}")
        dest = inside(inputs, name)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, dest)
        if sha(dest) != finger:
            raise Problem(f"Input changed while snapshotting: {name}")
        fingerprints[name] = finger
    plan["files"] = fingerprints
    registry_dir = stage / "audit"
    for row in plan.get("registry_status", {}).values():
        if row.get("receipt"):
            if work is None:
                raise Problem("Remote receipt needs an actual prepare work folder")
            file = inside(work, row["file"])
            dest = inside(registry_dir, row["file"])
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)
    if plan.get("transcripts"):
        from documents import crop
        folder = stage / "audit" / "transcriptions"
        folder.mkdir()
        for i, transcript in enumerate(plan["transcripts"], 1):
            crop(inputs, transcript["original"], transcript["page"], transcript["box"], transcript["quote"], folder / f"crop-{i}.png")
        dump(folder / "manifest.json", plan["transcripts"])
    dump(stage / "audit" / "reviewed-plan.json", plan)
    return inputs


def execute(case_path, out, plan, work=None):
    out = out.resolve()
    case = case_data(case_path)
    plan = normalize_plan(plan)
    root = case_path.parent
    if out == root or root.is_relative_to(out):
        raise Problem("Use a distinct output directory below or outside the input directory")
    with output_lock(out):
        try:
            with tempfile.TemporaryDirectory(prefix=".citation-stage-", dir=out.parent) as temporary:
                stage = Path(temporary)
                inputs = snapshot(case_path, root, stage, plan, work)
                ledger, facts = materialize(case, inputs, stage, plan, stage / "audit")
                dump(stage / "ledger.json", ledger)
                result, issues = contract_result(case, facts, plan, stage)
                if issues:
                    ledger["contract_issues"] = issues
                    facts["status"] = ledger["status"] = "failed"
                    facts["verified"] = facts["ready_for_delivery"] = False
                    facts["uncertainty"] = [*facts["uncertainty"], *[{"status": "contract-failed", "reason": issue} for issue in issues]]
                    result, _ = contract_result(case, facts, plan, stage)
                public = [name for name in files_in(stage)
                          if name.startswith("audit/") or name in ledger["artifacts"].values() or name.startswith("original.")]
                ledger["artifact_sha256"] = {name: sha(inside(stage, name)) for name in public if name != "ledger.json"}
                dump(stage / "ledger.json", ledger)
                dump(stage / "result.json", result)
                publish(out, stage, [*public, "result.json"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            failure_path = out / ".citation-sync-failure.json"
            if failure_path.exists() and not (out / MANIFEST).exists():
                raise
            dump(failure_path, {"case_id": case["case_id"], "status": "failed", "reason": str(exc)})
            raise
    print(json.dumps({"status": ledger["status"], "result": str(out / "result.json"),
                      "open_items": len(ledger["pending"]), "contract_issues": ledger.get("contract_issues", [])}, ensure_ascii=True))
    if ledger["status"] == "failed":
        raise SystemExit(2)


def failed_preparation(case_path, out, reason):
    out = out.resolve()
    root = case_path.parent
    if out == root or root.is_relative_to(out):
        return
    with output_lock(out):
        dump(out / ".citation-sync-failure.json",
             {"case_id": case_data(case_path)["case_id"], "status": "failed", "reason": str(reason)})


def verify(case_path, out):
    case = case_data(case_path)
    out = out.resolve()
    with output_lock(out):
        if (out / ".citation-sync-failure.json").is_file():
            raise Problem("Latest publication failed. See .citation-sync-failure.json.")
        payload, ledger = load(out / "result.json"), load(out / "ledger.json")
        if case["case_id"] != payload["case_id"] or case["case_id"] != ledger["case_id"]:
            raise Problem("Output case_id does not match input")
        if ledger["status"] == "failed":
            raise Problem("Output has failed status. Review the ledger.")
        manifest = load(out / MANIFEST)
        if set(manifest["files"]) != {*ledger["artifact_sha256"], "ledger.json", "result.json"}:
            raise Problem("Ownership and artifact hashes disagree")
        for name, value in ledger["artifact_sha256"].items():
            if sha(inside(out, name)) != value:
                raise Problem(f"Artifact SHA-256 mismatch: {name}")
        audit = out / "audit"
        plan = load(audit / "reviewed-plan.json")
        inputs = audit / "inputs"
        if plan["files"] != ledger["input_fingerprints"]:
            raise Problem("Audited original fingerprints contradict the ledger")
        for name, value in plan["files"].items():
            if sha(inside(inputs, name)) != value:
                raise Problem(f"Archived input was changed: {name}")
            live = inside(case_path.parent, name)
            if live.exists() and sha(live) != value:
                raise Problem(f"Current input differs from reviewed input: {name}")
        with tempfile.TemporaryDirectory(prefix=".citation-verify-", dir=out.parent) as temporary:
            temp = Path(temporary)
            fresh, facts = materialize(case, inputs, temp, plan, audit, replay=True)
            for field in ("origins", "citations", "changes", "held_scopes", "scopes", "bindings",
                          "registry", "field_decisions", "identity_decisions", "aliases"):
                if fresh[field] != ledger[field]:
                    raise Problem(f"Source replay disagrees with ledger {field}")
            for key, name in fresh["artifacts"].items():
                if name in {"ledger.json", "author-review.md"}:
                    continue
                actual, expected = inside(out, name), inside(temp, name)
                if name.endswith(".docx"):
                    from zipfile import ZipFile
                    with ZipFile(actual) as a, ZipFile(expected) as b:
                        if a.namelist() != b.namelist() or any(a.read(member) != b.read(member) for member in a.namelist()):
                            raise Problem(f"Reopened DOCX differs from source replay: {name}")
                elif sha(actual) != sha(expected):
                    raise Problem(f"Reopened artifact does not match replay from original sources: {name}")
            preview_notes = [row for row in ledger["pending"] if row.get("status") == "preview-review"]
            if ledger["pending"] != [*fresh["pending"], *preview_notes] or fresh["main"] != ledger["main"]:
                raise Problem("Output pending items or main artifact differ from source replay")
            if "preview" in ledger["artifacts"]:
                sample = inside(out, ledger["artifacts"]["preview"])
                if not sample.read_bytes().startswith(b"%PDF-"):
                    raise Problem("Native preview is not a PDF")
                facts["artifacts"]["preview"] = sample.name
            expected_status = "partial" if ledger["pending"] else "complete"
            if expected_status != ledger["status"]:
                raise Problem("Output status disagrees with independently checked results")
            facts.update(status=expected_status, uncertainty=ledger["pending"], ready_for_delivery=expected_status == "complete")
            expected_result, errors = contract_result(case, facts, plan, out)
            if errors or expected_result != payload:
                raise Problem("Result-contract validation failed: " + ("; ".join(errors) or "result does not match audited values"))
    print(json.dumps({"case_id": case["case_id"], "verified": True, "status": ledger["status"], "ready_for_delivery": expected_status == "complete"}, ensure_ascii=True))


def checkpoint(case_path, draft, out):
    case = case_data(case_path)
    source = inside(case_path.parent, draft)
    Manuscript(source)
    with output_lock(out):
        path = out / ("checkpoint" + source.suffix)
        previous = load(out / MANIFEST) if (out / MANIFEST).is_file() else {"files": []}
        if (out / "result.json").exists() and "result.json" in previous["files"]:
            if load(out / "result.json").get("status") in {"complete", "partial"}:
                raise Problem("A finished run exists. Use a separate output directory for a new checkpoint.")
        with tempfile.TemporaryDirectory(prefix=".citation-checkpoint-", dir=out.parent) as temporary:
            stage = Path(temporary)
            shutil.copyfile(source, stage / path.name)
            basic = {"case_id": case["case_id"], "status": "partial", "main_result": path.name,
                     "revised": path.name, "artifacts": {"revised": path.name}, "sources": [],
                     "changes": [], "uncertainty": [{"status": "checkpoint", "reason": "Citation and evidence review in progress"}],
                     "verified": False, "ready_for_delivery": False}
            result, issues = contract_result(case, basic, {}, stage)
            dump(stage / "result.json", result)
            files = [path.name, "result.json"]
            if issues:
                dump(stage / "checkpoint-review.json", {"contract_issues": issues})
                files.append("checkpoint-review.json")
            publish(out, stage, files)
    print(json.dumps({"checkpoint": str(path), "contract_issues": issues}, ensure_ascii=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("inspect", "checkpoint", "run", "verify"):
        item = sub.add_parser(command)
        item.add_argument("--case", type=Path, required=True)
        if command in {"inspect", "run"}:
            item.add_argument("--work", type=Path)
        if command in {"checkpoint", "run", "verify"}:
            item.add_argument("--out", type=Path, required=True)
        if command == "checkpoint":
            item.add_argument("--draft", required=True)
        if command == "run":
            item.add_argument("--plan", type=Path, required=True)
    args = parser.parse_args()
    case = args.case.resolve()
    if args.command == "inspect":
        info = inspect_case(case)
        if args.work:
            args.work.mkdir(parents=True, exist_ok=True)
            dump(args.work / "inspect.json", info)
        print(json.dumps(info, ensure_ascii=True, indent=2))
    elif args.command == "checkpoint":
        checkpoint(case, args.draft, args.out.resolve())
    elif args.command == "run":
        execute(case, args.out, load(args.plan), args.work)
    else:
        verify(case, args.out)


if __name__ == "__main__":
    run(main)
