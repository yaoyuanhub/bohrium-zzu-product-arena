"""Find text in a compatible layout, retaining physical PDF anchors."""
import argparse
import json
from pathlib import Path

from compat_layout import search
from contract import read


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("layout", type=Path)
    cli.add_argument("phrase")
    args = cli.parse_args()
    print(json.dumps(search(read(args.layout), args.phrase), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
