"""Publish immutable evidence and recover interrupted fixed-name root updates."""
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path

from common import Invalid, atomic_write, digest, file_digest, json_bytes, read_json, write_json
from graph import require

EXPORTS = ("graph.md", "query-results.md", "graph.graphml")
VISIBLE = (*EXPORTS, "graph.json", "query-results.json", "answers.json", "validation.json", "final-validation.json")
REQUIRED_FILES = {"result.json", "graph.json", "query-results.json", "answers.json", "candidate.json",
                  "material-index.json", "settings.json", "validation.json", "final-validation.json", *EXPORTS}
SWITCH = ".publish-switch.json"
ACTIVE = ".active-snapshot.json"


@contextmanager
def publish_lock(output):
    output.mkdir(parents=True, exist_ok=True)
    with (output / ".publish.lock").open("a+b") as stream:
        if os.name == "nt":
            import msvcrt
            # A Windows byte-range lock can extend past EOF. Keep the lock file fixed.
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


def safe_name(name):
    return (isinstance(name, str) and bool(name) and name not in {".", ".."}
            and not any(char in name for char in '/\\:\0'))


def root_attachment_name(name):
    return (safe_name(name) and not name.startswith(".")
            and name.lower() not in {"result.json", "evidence", "verification.json"})


def result_hash(reference):
    require(isinstance(reference, str) and re.fullmatch(r"[a-f0-9]{64}(?:-[a-f0-9]{64})?", reference),
            "invalid snapshot reference")
    return reference.split("-", 1)[0]


def staged_snapshot(output, reference):
    sha = result_hash(reference)
    folder = output / "evidence" / reference
    info = read_json(folder / "verification.json")
    require(info["result_sha256"] == sha and info["files"]["result.json"] == sha,
            "snapshot fingerprint does not match its result")
    if reference != sha:
        require(reference == f"{sha}-{file_digest(folder / 'verification.json')}",
                "snapshot reference does not match its verification manifest")
    version = info.get("format", 1)
    kind = info.get("kind", "verified")
    require((version, kind) in {(1, "verified"), (2, "verified"), (2, "initial"),
                               (3, "verified"), (3, "initial")},
            "unknown snapshot format")
    required = {"result.json", "settings.json", "initial-validation.json"} if kind == "initial" else REQUIRED_FILES
    if kind == "verified" and version >= 2:
        required = required | {"intake-summary.json"}
    require(required <= info["files"].keys(), "verification omits required artifacts")
    for name, file_sha in info["files"].items():
        require(safe_name(name) and file_digest(folder / name) == file_sha,
                f"evidence fingerprint mismatch for {name}")
    root_files = info.get("root_files", {})
    sources = info.get("root_sources", {})
    require(version == 1 or root_files.keys() == sources.keys(), "root attachment bindings are incomplete")
    attachments = {}
    for name, file_sha in root_files.items():
        require(root_attachment_name(name), f"invalid root attachment name: {name}")
        exported = sources.get(name)
        if version == 1:
            exported = next((key for key in EXPORTS if info["files"].get(key) == file_sha), None)
        allowed = VISIBLE if version >= 3 else EXPORTS
        require(exported in allowed and info["files"][exported] == file_sha,
                f"root attachment {name} does not match a frozen export")
        attachments[name] = (folder / exported).read_bytes()
    return folder, info, attachments


def read_root(output):
    path = output / "result.json"
    return path.read_bytes() if path.exists() else None


def active_reference(output, sha):
    path = output / ACTIVE
    if path.exists():
        reference = read_json(path)["snapshot"]
        if result_hash(reference) == sha:
            return reference
    return sha


def select_snapshot(output, reference):
    path = output / ACTIVE
    if reference and reference != result_hash(reference):
        write_json(path, {"snapshot": reference})
    else:
        path.unlink(missing_ok=True)


def align_attachments(output, selected, other):
    for name, data in selected.items():
        path = output / name
        if not path.exists() or path.read_bytes() != data:
            atomic_write(path, data)
    for name in other.keys() - selected.keys():
        path = output / name
        if path.exists():
            require(path.read_bytes() == other[name], f"unexpected content in transaction attachment {name}")
            path.unlink()


def recover_locked(output):
    """The current root result is the commit point. Finish or reverse the staged switch."""
    path = output / SWITCH
    if not path.exists():
        return
    journal = read_json(path)
    prior, staged = journal["previous"], journal["next"]
    prior_sha, next_sha = result_hash(prior) if prior else None, result_hash(staged)
    root = read_root(output)
    root_sha = digest(root) if root is not None else None
    require(root_sha in (prior_sha, next_sha), "root result matches neither side of interrupted publication")
    chosen = active_reference(output, root_sha) if prior_sha == next_sha else (
        staged if root_sha == next_sha else prior
    )
    require(chosen in (prior, staged), "active snapshot matches neither side of interrupted publication")
    before = staged_snapshot(output, prior)[2] if prior else {}
    after = staged_snapshot(output, staged)[2]
    selected, other = (after, before) if chosen == staged else (before, after)
    align_attachments(output, selected, other)
    select_snapshot(output, chosen)
    path.unlink()


def current_locked(output):
    recover_locked(output)
    root = read_root(output)
    if root is None:
        return None
    reference = active_reference(output, digest(root))
    folder, info, attachments = staged_snapshot(output, reference)
    for name, data in attachments.items():
        require((output / name).read_bytes() == data, f"root attachment fingerprint mismatch for {name}")
    return root, folder, {**info, "snapshot_ref": reference}, attachments


def load_snapshot(output, required=True):
    # Readers using the CLI share the lock with publishers. The returned snapshot is immutable.
    with publish_lock(output):
        current = current_locked(output)
        require(current is not None or not required, "output has no published result.json")
        return current[:3] if current else None


def root_bindings(case, files, full=False):
    declared = case.get("root_artifacts", {})
    require(isinstance(declared, dict), "root_artifacts must map root names to generated files")
    require(len(declared) == len({name.casefold() for name in declared}), "root attachment names must be unique")
    for name, value in declared.items():
        require(root_attachment_name(name), f"invalid root attachment name: {name}")
        require(isinstance(value, str) and value in EXPORTS and value in files,
                f"unknown generated root attachment: {value}")
    standard = {name: name for name in VISIBLE} if full else {}
    for name, source in declared.items():
        collision = next((key for key in standard if key.casefold() == name.casefold()), None)
        require(collision is None or collision == name == source,
                f"fixed attachment collides with a regular deliverable: {name}")
    return {**standard, **declared}


def install_snapshot(output, files, info):
    sha = info["result_sha256"]
    evidence = output / "evidence"
    evidence.mkdir(exist_ok=True)
    snapshot = evidence / sha
    contents = {**files, "verification.json": json_bytes(info)}

    def matches(folder):
        return ({path.name for path in folder.iterdir()} == contents.keys()
                and all((folder / name).read_bytes() == data for name, data in contents.items()))

    # A compact root can stay byte-identical while a fixed export changes.
    if snapshot.exists() and not matches(snapshot):
        snapshot = evidence / f"{sha}-{digest(contents['verification.json'])}"
    if snapshot.exists():
        require(matches(snapshot), "snapshot reference already points to a different evidence set")
    else:
        with tempfile.TemporaryDirectory(dir=evidence, prefix=".staging-") as temp:
            staging = Path(temp) / "snapshot"
            staging.mkdir()
            for name, data in contents.items():
                atomic_write(staging / name, data)
            os.replace(staging, snapshot)
    staged_snapshot(output, snapshot.name)
    return snapshot.name


def switch_locked(output, current, files, info):
    previous = current[2]["snapshot_ref"] if current else None
    before = current[3] if current else {}
    after = {name: files[key] for name, key in info["root_sources"].items()}
    for name in after.keys() - before.keys():
        require(not (output / name).exists(), f"root attachment would replace an unmanaged file: {name}")
    target = install_snapshot(output, files, info)
    if previous == target:
        return
    journal = output / SWITCH
    write_json(journal, {"previous": previous, "next": target})
    try:
        # Keep old-only attachments until the root switches. A process killed at any
        # point leaves an immutable pair and a journal for the next CLI invocation.
        align_attachments(output, after, {})
        if previous is None or result_hash(previous) != result_hash(target):
            atomic_write(output / "result.json", files["result.json"])
        # For identical result bytes the active snapshot record is the commit point.
        select_snapshot(output, target)
        align_attachments(output, after, before)
        journal.unlink()
    except OSError:
        recover_locked(output)
        raise


def publish(output, case, facts, files, report, initial=False):
    bindings = {} if initial else root_bindings(case, files, full=True)
    info = {"format": 3, "kind": "initial" if initial else "verified",
            "case_id": case["case_id"], "status": report["status"],
            "result_sha256": digest(files["result.json"]), "case_sha256": facts["case_sha256"],
            "task_sha256": facts["task_sha256"], "query_count": report["query_count"],
            "response_count": report["response_count"],
            "files": {name: digest(data) for name, data in files.items()},
            "root_files": {name: digest(files[key]) for name, key in bindings.items()},
            "root_sources": bindings}
    with publish_lock(output):
        current = current_locked(output)
        if current:
            prior = current[2]
            require(prior["case_id"] == case["case_id"], "output folder already belongs to a different case")
            if initial:
                return "kept_existing"
            require(prior["status"] != "success" or info["status"] == "success",
                    "a partial candidate cannot replace a published success")
        switch_locked(output, current, files, info)
    return "published"
