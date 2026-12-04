"""Apply author-specified citation placements using native Pandoc or LaTeX keys."""
import argparse
from pathlib import Path

from common import load, run
from sync import execute
from workflow import inspect_case


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--draft", required=True, help="Path relative to the case")
    parser.add_argument("--placements", type=Path, required=True, help="JSON array of exact quote placements")
    parser.add_argument("--style", choices=["pandoc", "latex"], required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    case = args.case.resolve()
    plan = inspect_case(case, "edit", args.draft, style=args.style)["plan"]
    plan["placements"] = load(args.placements)
    execute(case, args.out, plan)


if __name__ == "__main__":
    run(main)
