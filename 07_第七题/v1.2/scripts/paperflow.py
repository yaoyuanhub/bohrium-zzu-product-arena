"""Prepare evidence cards, search originals, and finish a reviewed case."""
import argparse
import json
from pathlib import Path

from common import Problem, dump, inside, load, run, sha, unique
from documents import Search, crop, extract, lookup, manual_table
from measurements import proof_measurements
from documents import select
from sync import execute, failed_preparation
from workflow import prepare, reviewed_plan


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command in ("prepare", "search", "transcribe", "table", "finish"):
        subparser = sub.add_parser(command)
        subparser.add_argument("--case", type=Path, required=True)
        subparser.add_argument("--work", type=Path, required=True)
        if command == "prepare":
            subparser.add_argument("--draft")
            subparser.add_argument("--mode", choices=["auto", "edit", "catalog"], default="auto")
            subparser.add_argument("--style")
            subparser.add_argument("--source", action="append", default=[])
            subparser.add_argument("--aliases", type=Path)
            subparser.add_argument("--registry", action="append", default=[])
            subparser.add_argument("--check-doi", action="store_true")
            subparser.add_argument("--doi-limit", type=int, default=8)
        elif command == "search":
            subparser.add_argument("--query", action="append", default=[])
            subparser.add_argument("--limit", type=int, default=6)
            subparser.add_argument("--source")
            subparser.add_argument("--field")
            subparser.add_argument("--where", default="{}")
            subparser.add_argument("--observations", action="store_true")
        elif command == "transcribe":
            subparser.add_argument("--source", required=True)
            subparser.add_argument("--page", type=int, required=True)
            subparser.add_argument("--box", type=float, nargs=4, required=True)
            subparser.add_argument("--quote", required=True)
        elif command == "table":
            subparser.add_argument("--source", required=True)
            subparser.add_argument("--page", type=int, required=True)
            subparser.add_argument("--x", nargs="+", type=float, required=True)
            subparser.add_argument("--y", nargs="+", type=float, required=True)
            subparser.add_argument("--caption", default="")
            subparser.add_argument("--header-rows", type=int, default=1)
            subparser.add_argument("--note-box", type=float, nargs=4)
        else:
            subparser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    case = args.case.resolve()
    args.work = args.work.resolve()
    if args.command == "prepare":
        value = prepare(case, args.work, args.draft, args.mode, args.style, args.source, args.aliases,
                        args.registry, args.check_doi, max(0, min(args.doi_limit, 25)))
        print(json.dumps({"mode": value["plan"]["mode"], "review": str(args.work / "review.md"),
                          "draft_candidates": value["draft_candidates"]}, ensure_ascii=True))
    elif args.command == "finish":
        try:
            plan = reviewed_plan(case, args.work)
        except (OSError, ValueError, KeyError, TypeError) as error:
            failed_preparation(case, args.out, error)
            raise
        dump(args.work / "reviewed-plan.json", plan)
        execute(case, args.out, plan, args.work)
    else:
        plan = load(args.work / "plan-base.json")
        if args.command == "search":
            if args.field and not args.source:
                raise Problem("--field needs --source")
            if args.source and args.source not in plan["sources"]:
                raise Problem("Source is not registered in the prepared case")
            cards = [card for card in load(args.work / "cards.json") if not args.source or card["original"] == args.source]
            if args.field:
                original = inside(case.parent, args.source)
                if load(args.work / "session.json")["files"][args.source] != sha(original):
                    raise Problem("Structured source changed since prepare")
                where = json.loads(args.where, object_pairs_hook=unique)
                if not isinstance(where, dict):
                    raise Problem("--where requires a JSON object")
                hits = lookup(original, args.field, where)
                cards_by_record = {card["location"]["record"]: card["id"] for card in cards if card["kind"] == "record"}
                results = [dict(hit, card=cards_by_record.get(hit["record"])) for hit in hits]
                payload = {"count": len(results), "results": results[:max(1, min(25, args.limit))]}
                if args.observations:
                    index = {card["id"]: card for card in cards}
                    for hit in payload["results"]:
                        card = index[hit["card"]]
                        proof = select(case.parent,card,{"field":args.field,"where":where})
                        hit["observations"] = proof_measurements(proof,plan.get("observation_aliases"))
            else:
                if not args.query:
                    raise Problem("Supply --query or a structured --field query")
                candidates = Search(cards).rank(args.query, max(1, min(25, args.limit)))
                payload = {"count": len(candidates), "results": candidates}
                if args.observations:
                    for card in candidates:
                        if card["kind"] in {"text","transcript"}:
                            proof = select(case.parent,card,{"quote":card["quote"]})
                            card["observations"] = proof_measurements(proof,plan.get("observation_aliases"))
            print(json.dumps(payload, ensure_ascii=True, indent=2))
        elif args.command == "transcribe":
            if args.source not in plan["sources"]:
                raise Problem("Transcription source must be in the prepared source list")
            if load(args.work / "session.json")["files"][args.source] != sha(inside(case.parent, args.source)):
                raise Problem("Transcription source changed since prepare")
            output = args.work / f"transcription-{len(plan['transcripts'])+1}.png"
            entry = crop(case.parent, args.source, args.page, args.box, args.quote, output)
            plan["transcripts"].append(entry)
            previous = [c for c in load(args.work / "cards.json") if c["original"] != args.source]
            updated, _ = extract(case.parent, args.source, plan["transcripts"], plan.get("grids"))
            dump(args.work / "plan-base.json", plan)
            dump(args.work / "cards.json", previous + updated)
            card = [item for item in updated if item["kind"] == "transcript"][-1]
            print(json.dumps({"card": card["id"], "crop": str(output), "status": "manually-read"}, ensure_ascii=True))
        else:
            if args.source not in plan["sources"] or load(args.work / "session.json")["files"][args.source] != sha(inside(case.parent, args.source)):
                raise Problem("Manual grid requires an unchanged prepared PDF")
            grid = {"original": args.source, "page": args.page, "x": args.x, "y": args.y,
                    "caption": args.caption, "header_rows": args.header_rows, "note_box": args.note_box}
            manual_table(case.parent, grid)
            plan.setdefault("grids", []).append(grid)
            previous = [c for c in load(args.work / "cards.json") if c["original"] != args.source]
            updated, _ = extract(case.parent, args.source, plan.get("transcripts"), plan["grids"])
            dump(args.work / "plan-base.json", plan)
            dump(args.work / "cards.json", previous + updated)
            print(json.dumps({"card": updated[-1]["id"], "status": "table-extracted"}, ensure_ascii=True))


if __name__ == "__main__":
    run(main)
