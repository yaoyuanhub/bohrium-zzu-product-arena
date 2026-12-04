"""Build a byte-bound sentence inventory for UTF-8 Markdown, text and TeX."""
import argparse
import bisect
import re
from pathlib import Path

from common import decode, digest, execute, json_bytes, publish

FENCE = re.compile(r"^[ \t]*(\x60{3,}|~{3,})")
HEADING = re.compile(r"^[ \t]*(?:#{1,6}[ \t]+|\\(?:sub)*section\*?\b|\\chapter\*?\b)")
LAYOUT = re.compile(r"^[ \t]*(?:[|>]|[-*+]\s|\d+[.)]\s|---+\s*$|\\(?:begin|end)\{)")
DISPLAY = re.compile(r"^[ \t]*(\${2}|\\\[|\\begin\{(?:equation|align|gather|multline|displaymath)\*?\})")
LITERAL = re.compile(
    r"(?<!\x60)(\x60+)(?!\x60)[^\n]*?(?<!\x60)\1(?!\x60)|"
    r"(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$|(?<!\\)\$(?:\\.|[^$\r\n])+(?<!\\)\$|"
    r"\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|"
    r"https?://[^\s<>)]+[A-Za-z0-9/#=_-]|"
    r"\b(?:e\.g|i\.e|et\s+al|cf|vs|figs?|eqs?|refs?|no|dr|prof|mr|mrs|"
    r"approx|vol|sec|resp|dept)\.|"
    r"\b(?:[A-Za-z]\.){2,}|(?<=\d)\.(?=\d)",
    re.IGNORECASE,
)
END = re.compile(r"[。！？!?…]+[”’」』）\"')\]]*|\.+[”’」』）\"')\]]*(?=\s|$)")


def positions(text, offset=0):
    masked = list(text)
    for match in LITERAL.finditer(text):
        masked[match.start():match.end()] = "x" * len(match.group())
    start = 0
    for boundary in list(END.finditer("".join(masked))) + [None]:
        stop = boundary.end() if boundary else len(text)
        segment = text[start:stop]
        if segment.strip():
            yield offset + start + len(segment) - len(segment.lstrip()), offset + start + len(segment.rstrip())
        start = stop


def segments(text):
    cursor = 0
    prose_start = None
    block_end = None
    for line in text.splitlines(keepends=True):
        fence = FENCE.match(line)
        display = DISPLAY.match(line)
        kind = None
        if block_end:
            kind = "layout"
            if block_end.fullmatch(line.strip()):
                block_end = None
        elif fence:
            delimiter = fence.group(1)
            block_end = re.compile(re.escape(delimiter[0]) + "{" + str(len(delimiter)) + ",}")
            kind = "layout"
        elif display:
            marker = display.group(1)
            closing = {"$$": "$$", r"\[": r"\]"}.get(marker, marker.replace("begin", "end"))
            if closing not in line[display.end():]:
                block_end = re.compile(re.escape(closing))
            kind = "layout"
        elif HEADING.match(line):
            kind = "heading"
        elif LAYOUT.match(line):
            kind = "structure"
        if kind or not line.strip():
            if prose_start is not None:
                yield from ((a, b, "prose") for a, b in positions(text[prose_start:cursor], prose_start))
                prose_start = None
            if kind and line.strip():
                yield cursor + len(line) - len(line.lstrip()), cursor + len(line.rstrip()), kind
        elif prose_start is None:
            prose_start = cursor
        cursor += len(line)
    if prose_start is not None:
        yield from ((a, b, "prose") for a, b in positions(text[prose_start:], prose_start))


def inventory(path, locator):
    data = path.read_bytes()
    text = decode(data)
    locator = locator or path.name
    starts = [0] + [match.end() for match in re.finditer(r"\r\n|[\r\n]", text)]
    rows = []
    for number, (start, end, kind) in enumerate(segments(text), 1):
        line = bisect.bisect_right(starts, start)
        column = start - starts[line - 1] + 1
        sentence = text[start:end]
        rows.append({"id": "M{:04d}".format(number), "locator": "{} / line {}, column {}".format(locator, line, column),
                     "kind": kind, "before": sentence, "after": sentence, "types": ["pending"], "reason": ""})
    return {"source": path.name, "sha256": digest(data), "style": {}, "terms": [], "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--locator", help="Original file, native document anchor or JSON Pointer")
    args = parser.parse_args()
    plan = inventory(args.source, args.locator)
    publish(args.plan.parent, {args.plan.name: json_bytes(plan)}, exclusive=True)
    print("{} candidates".format(len(plan["rows"])))


if __name__ == "__main__":
    raise SystemExit(execute(main))
