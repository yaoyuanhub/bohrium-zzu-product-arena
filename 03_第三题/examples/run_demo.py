"""Replay the synthetic example through the actual Skill CLI."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent
FLOW = HERE.parent / "scripts" / "notes_flow.py"


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def signature(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def run(root):
    work, out = root / "work", root / "output"
    case = HERE / "case.json"

    def call(name, *extra):
        args = [sys.executable, str(FLOW), name, "--work", str(work)]
        if name in {"init", "index", "write", "check"}:
            args.extend(["--case", str(case)])
        if name in {"init", "write", "check"}:
            args.extend(["--out", str(out)])
        return json.loads(subprocess.check_output([*args, *extra], encoding="utf-8"))

    call("init")
    assert load(out / "result.json")["status"] == "partial"
    call("check")
    index = call("index")
    call("outline")
    assert call("read", "--section", "D1.S003", "--max-chars", "12")["next"]
    assert call("locate", "--query", "12 lx")[0]["id"] == "D1.B0005"
    ledger = load(HERE / "ledger.json")
    ledger["index_signature"] = index["signature"]
    write(work / "ledger.json", ledger)
    call("write")
    call("check")
    review = {
        "task_sha256": signature(HERE / "task.md"),
        "ledger_sha256": signature(work / "ledger.json"),
        "index_signature": index["signature"],
        "questions": {"Q1": {"decision": "verified", "location": "task.md L3",
                             "reason": "两组中位数及未校准限制均有原文定位"}},
        "claims": {
            "C1": {"decision": "verified", "reason": "第 5 行说明同一输入与每种环境的次数"},
            "C2": {"decision": "verified", "reason": "第 9 行的两组中位数和限制与底稿一致"},
        },
    }
    write(work / "review.json", review)
    call("write", "--complete")
    result = load(out / "result.json")
    assert result["status"] == "success" and len(result["sources"]) == 3
    assert result["paper_card"]["term_index"]["median"] == ["C2"]
    assert "D1.B0005" in {ref["block"] for ref in result["sources"]}
    print(json.dumps(dict(call("check"), output=str(out)), ensure_ascii=False))


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else Path(tempfile.mkdtemp(prefix="paper-trail-demo-")))
