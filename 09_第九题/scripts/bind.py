"""Resolve exact source locations and remove draft source markers."""
import argparse
import re

from common import cli, read_text, relative, table
from evidence import location

TOKEN = re.compile(r"\{\{#\}\}|\{\{@([^{}]*)\}\}")


def bind(root, index, draft):
    header, rows = table(index)
    if any(key not in header for key in ("id", "file", "at")):
        raise ValueError("index needs id/file/at")
    sources = {}
    for _, row in rows:
        source_id = row["id"]
        if not re.fullmatch(r"[\w.-]+", source_id) or source_id in sources:
            raise ValueError("invalid or duplicate source ID: " + source_id)
        record = location(relative(root, row["file"]), row["at"])
        if not record["selected"].strip():
            raise ValueError("empty source quote: " + source_id)
        sources[source_id] = {"file": row["file"], "at": row["at"], "quote": record["selected"]}
    parts, spans = [], []
    position, offset, start = 0, 0, None
    for token in TOKEN.finditer(draft):
        preceding = draft[position:token.start()]
        if "{{#" in preceding or "{{@" in preceding:
            raise ValueError("malformed draft marker")
        parts.append(preceding)
        offset += len(preceding)
        if token[1] is None:
            if start is not None:
                raise ValueError("nested start marker")
            start = offset
        else:
            if start is None:
                raise ValueError("end marker without start")
            ids = [value.strip() for value in token[1].split(",")]
            if len(ids) != len(set(ids)) or any(value not in sources for value in ids):
                raise ValueError("unknown or repeated source IDs in binding")
            spans.append({"start": start, "end": offset, "source_ids": ids})
            start = None
        position = token.end()
    trailing = draft[position:]
    if "{{#" in trailing or "{{@" in trailing or start is not None:
        raise ValueError("unterminated or malformed marker")
    draft = "".join(parts) + trailing
    for span in spans:
        span["text"] = draft[span["start"]:span["end"]]
        if not span["text"].strip():
            raise ValueError("empty claim between markers")
    return {"draft": draft, "bindings": spans, "sources": sources}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("index")
    parser.add_argument("marked_draft")
    args = parser.parse_args()
    return bind(args.root, args.index, read_text(args.marked_draft)), 0


if __name__ == "__main__":
    raise SystemExit(cli(main))
