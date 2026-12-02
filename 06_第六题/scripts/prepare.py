"""Create editable source-anchored sentence candidates. No text is marked as reviewed."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from revise import CODE, MATH


BREAK = re.compile(r"""(?:[。！？!?]+|[.]+)(?:[”’」』）"']*)(?=\s|$|[\u3000-\u9fff])""")
# Common scientific abbreviations are case-insensitive; an isolated initial is upper-case only.
ABBREVIATION = re.compile(r"(?:(?i:\b(?:figs?|eqs?|refs?|dr|prof|vs|al|no|approx|dept)|e\.g|i\.e)|\b[A-Z])\.$")
ENVIRONMENT = re.compile(r"\\begin\{(equation\*?|align\*?|gather\*?|verbatim|tabular\*?)\}[\s\S]*?\\end\{\1\}")
FENCE = re.compile(r"(?m)^[ \t]*(\x60{3,}|~{3,})[^\r\n]*(?:\r?\n|\r)[\s\S]*?^[ \t]*\1[ \t]*(?=\r?$)")


def candidate_spans(text):
    # Mask only for locating boundaries. Every quote later comes from the untouched input.
    masked = list(text)
    for pattern in (FENCE, ENVIRONMENT, CODE, MATH):
        for match in pattern.finditer(text):
            masked[match.start():match.end()] = "x" * (match.end() - match.start())
    view = "".join(masked)
    for block in re.finditer(r"[^\r\n]+", view):
        data = block.group()
        if not data.strip():
            continue
        left = block.start()
        cuts = []
        if not data.lstrip().startswith(("#", "|", "\\section", "\\subsection")):
            for stop in BREAK.finditer(data):
                if data[stop.start()] == "." and ABBREVIATION.search(data[max(0,stop.start()-12):stop.end()]):
                    continue
                cuts.append(block.start() + stop.end())
        for right in cuts + [block.end()]:
            chunk = text[left:right]
            start = left + len(chunk) - len(chunk.lstrip())
            end = right - len(chunk) + len(chunk.rstrip())
            if end > start:
                yield start, end
            left = right


def seed(source_path, location):
    raw = source_path.read_bytes()
    text = raw.decode("utf-8-sig")
    rows = []
    for i, (start, end) in enumerate(candidate_spans(text), 1):
        original = text[start:end]
        rows.append(dict(id=f"S{i:04}", before=original, after=original, types=["pending"], reason=""))
    return dict(source=location, sha256=hashlib.sha256(raw).hexdigest(), terms=[], style={}, rows=rows)


if __name__ == "__main__":
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument("source", type=Path)
    args.add_argument("plan", type=Path)
    args.add_argument("--locator", help="original file, page range or JSON pointer")
    ns = args.parse_args()
    try:
        plan = seed(ns.source, ns.locator or ns.source.name)
        ns.plan.parent.mkdir(parents=True, exist_ok=True)
        with ns.plan.open("x", encoding="utf-8") as target:
            json.dump(plan, target, ensure_ascii=False, indent=2)
    except (OSError, ValueError) as err:
        sys.exit("prepare error: " + str(err))
    print(f"{len(plan['rows'])} candidate rows. Check segmentation and edit all pending decisions.")
