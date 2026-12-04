"""Inventory an input root without reading linked resources."""
import argparse

from common import InputFiles, cli, inventory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root")
    parser.add_argument("--exclude", action="append", default=[])
    args = parser.parse_args()
    items, errors = inventory(InputFiles(args.root, args.exclude))
    return {"items": items, "errors": errors}, 3 if errors else 0


if __name__ == "__main__":
    raise SystemExit(cli(main))
