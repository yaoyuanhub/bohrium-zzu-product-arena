"""Run the example in a new user-selected directory."""
import argparse
import json
from pathlib import Path
import shutil
import sys
import subprocess


def run(root, seconds):
    here = Path(__file__).resolve().parent
    scripts = here.parent / "scripts"
    root.mkdir(parents=True, exist_ok=False)
    out = root / "out"
    work = root / "work"
    out.mkdir()
    work.mkdir()
    paper = out / "paper"
    data = here / "data"
    brief = data / "signed.md"
    anchor = "Revision scope:"
    shutil.copytree(here / "paper", paper)
    shutil.copyfile(here / "result.next.json", out / "result.next.json")

    def call(module, *args):
        subprocess.run([sys.executable, "-B", str(scripts / (module + ".py")), *map(str, args)], check=True)

    call("build", "inspect", paper, "--report", work / "entry.json")
    call("build", "audit", paper, "--main", "main.tex", "--report", work / "audit.json")
    call("scope_table", data / "observations.csv", "--brief", brief, "--anchor", anchor,
         "--where", "1", "warm", "--carry", "--report", work / "scope.json")
    call("manuscript", "discover", data, "--draft", paper, "--task", here / "task.md",
         "--query", "warm run", "--budget", "1", "--report", work / "discover.json")
    call("manuscript", "verify", here / "decisions.json", data, paper,
         "--report", work / "decisions.json")
    call("check_facts", here / "facts.json", data, paper, work / "facts.json",
         "--brief", brief, "--scope-anchor", anchor)
    call("build", "build", paper, "--main", "main.tex", "--recipe", "direct", "--bindings",
         here / "bindings.json", "--seconds", seconds, "--record", work / "final")
    record = work / "final" / "build.json"
    pdf = json.loads(record.read_text(encoding="utf-8"))["pdf"]
    shutil.copyfile(record.parent / pdf, paper / "main.pdf")
    call("pdf_witness", paper / "main.pdf", "--find", "Warm-run voltage reading",
         "--find", "Fictional Voltage Reading Protocol", "--render", work / "pages",
         "--report", work / "pages.json")
    call("check_result", here / "case.json", out / "result.next.json", "--project", "paper",
         "--path-field", "/source", "--path-field", "/pdf", "--final-pdf", "paper/main.pdf",
         "--build-record", record, "--facts-report", work / "facts.json", "--sources", data,
         "--brief", brief, "--decision-report", work / "decisions.json",
         "--report", work / "delivery.json", "--publish-as", "result.json")
    print(out / "result.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--seconds", type=float, default=150)
    args = parser.parse_args()
    try:
        run(args.directory.resolve(), args.seconds)
    except subprocess.CalledProcessError as exc:
        raise SystemExit(exc.returncode) from None
