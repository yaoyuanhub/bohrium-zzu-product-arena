"""Materialize the synthetic demo in a new workspace directory."""
import argparse
import csv
import json
from pathlib import Path
from shutil import copyfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_work_dir", type=Path)
    args = parser.parse_args()
    source = Path(__file__).resolve().parent
    work = args.new_work_dir.resolve()
    if source.parent == work or source.parent in work.parents:
        parser.error("choose a workspace outside the installed Skill")
    data = json.loads((source / "tables.json").read_text(encoding="utf-8"))
    work.mkdir(parents=True, exist_ok=False)
    for group in ("input", "output"):
        destination = work / group
        destination.mkdir()
        for entry in sorted((source / group).iterdir()):
            if entry.is_file():
                copyfile(entry, destination / entry.name)
    for name in ("ledger.json", "marked.md"):
        copyfile(source / name, work / name)
    for name, rows in data.items():
        target = work / name
        with target.open("w", encoding="utf-8", newline="") as handle:
            csv.writer(handle, delimiter="\t" if target.suffix == ".tsv" else ",").writerows(rows)
    print(work)


if __name__ == "__main__":
    main()
