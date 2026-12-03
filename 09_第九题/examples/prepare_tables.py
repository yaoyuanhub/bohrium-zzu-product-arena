"""Prepare the tabular teaching examples in a writable directory. No external dependencies."""
import argparse
import csv
import json
import shutil
from pathlib import Path


def prepare(destination):
    source = Path(__file__).resolve().parent
    destination = destination.resolve()
    if destination == source or source in destination.parents:
        raise ValueError("use a new working directory outside the installed examples")
    tables = json.loads((source / "tables.json").read_text(encoding="utf-8"))
    names = ("index.tsv", "revision.tsv", "input/timing.csv", "input/figure-index.tsv")
    if set(tables) != set(names):
        raise ValueError("example table names differ from the bundled example inventory")
    for name in names:
        rows = tables[name]
        if not rows or not all(isinstance(row, list) and len(row) == len(rows[0])
                               and all(isinstance(cell, str) for cell in row) for row in rows):
            raise ValueError("invalid row in " + name)
    destination.mkdir(parents=True, exist_ok=False)
    shutil.copytree(source / "input", destination / "input")
    for template in source.iterdir():
        if template.is_file() and template.suffix in {".md", ".json"} and template.name != "tables.json":
            shutil.copyfile(template, destination / template.name)
    for name in names:
        path = destination / name
        with path.open("w", encoding="utf-8", newline="") as handle:
            csv.writer(handle, delimiter="," if name.endswith(".csv") else "\t",
                       lineterminator="\n").writerows(tables[name])
    return destination


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new directory for these examples")
    args = parser.parse_args()
    try:
        print(prepare(args.destination))
    except (OSError, ValueError) as exc:
        parser.exit(1, "example setup: %s\n" % exc)
