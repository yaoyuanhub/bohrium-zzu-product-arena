"""Exercise the public CLI on independent synthetic teaching material."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    base = parser.parse_args().destination.resolve()
    if base.exists() and any(base.iterdir()):
        parser.error("Choose a new or empty destination directory")
    demo = Path(__file__).resolve().parent
    scripts = demo.parent / "scripts"
    source, work, out = (base / name for name in ("input", "work", "out"))
    source.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(demo / "laboratory.txt", source / "laboratory.txt")
    (source / "case.json").write_text(json.dumps({
        "case_id": "synthetic-optics-class",
        "files": ["laboratory.txt"],
        "output_contract": {"fields": {
            "case_id": "string", "status": "string", "answers": "array",
            "findings": "array", "evidence": "array", "sources": "array", "uncertainty": "array", "changes": "array"
        }}
    }), encoding="utf-8")
    (source / "task.md").write_text(
        "Extract independent findings about the tabletop optical instrument and correction.",
        encoding="utf-8"
    )

    def call(script, *args):
        subprocess.run([sys.executable, "-B", str(scripts / script), *map(str, args)], check=True)

    call("study.py", "load", "--input", source, "--work", work, "--out", out)
    call("study.py", "read", "--work", work, "--section", "Results")
    claims = json.loads((demo / "claims.json").read_text(encoding="utf-8"))
    for number, batch in enumerate((claims[:10], claims[10:]), 1):
        (work / "batches" / f"{number:02d}.json").write_text(json.dumps(batch), encoding="utf-8")
    state = work / "state.json"
    record = json.loads(state.read_text(encoding="utf-8"))
    record["status"] = "success"
    state.write_text(json.dumps(record), encoding="utf-8")
    fields = work / "answers.json"
    fields.write_text(json.dumps({"answers": [{"answer": "The drift depended on mounting and ambient conditions.",
                                                 "claim_ids": ["@p01", "@p02"]}]}), encoding="utf-8")
    call("study.py", "build", "--work", work, "--fields", fields)
    call("replay.py", work / "ledger.json", "--root", source)
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert len(result["findings"]) == 20 and result["status"] == "success"


if __name__ == "__main__":
    main()
