"""Parse one PDF into a compatible JSON layout, text listing and table TSV."""
import argparse
from pathlib import Path
import subprocess
from xml.etree.ElementTree import ParseError

from compat_io import atomic_text
from compat_layout import parse_document
from compat_tables import write_table_index
from contract import write


def save_layout(dest, layout):
    write(dest, layout)
    write_table_index(dest.with_suffix(".tables.tsv"), layout)
    text = "\n".join(f'[{line["id"]}] {line.get("display_text", line["text"])}'
                     for page in layout["pages"] for line in page["lines"])
    with atomic_text(dest.with_suffix(".txt")) as stream:
        stream.write(text + "\n")


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("pdf", type=Path)
    cli.add_argument("json", type=Path)
    cli.add_argument("--lang", default="eng")
    args = cli.parse_args()
    try:
        save_layout(args.json, parse_document(args.pdf, args.lang))
    except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ParseError) as exc:
        write(args.json, {"file": args.pdf.name, "status": "partial", "pages": [], "issues": [{"reason": str(exc)}]})
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
