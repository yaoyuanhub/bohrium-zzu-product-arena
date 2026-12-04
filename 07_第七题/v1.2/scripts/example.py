"""Generate a synthetic demonstration and exercise the public workflow."""
import argparse
import json
from pathlib import Path
import subprocess
import sys

from common import dump, load


def command(name, *args):
    subprocess.run([sys.executable, "-B", str(Path(__file__).with_name(name)), *map(str, args)], check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, required=True)
    parser.add_argument("--reject", action="store_true", help="Demonstrate keeping a manuscript when the selected observation is in the wrong group")
    args = parser.parse_args()
    base = args.dir.resolve()
    base.mkdir(parents=True, exist_ok=True)
    root = base / "input"
    root.mkdir()
    work, out = base / "work", base / "output"
    case = root / "case.json"
    dump(case, {"case_id": "synthetic-example", "draft": "draft.md", "sources": {"lib1/study": "article.txt"},
                "output_contract": {"type": "object", "properties": {
                    "case_id": {"type": "string"}, "status": {"enum": ["complete", "partial"]},
                    "main_result": {"type": "file"}, "sources": {"type": "array"}},
                    "required": ["case_id", "status", "main_result", "sources"], "additionalProperties": False}})
    dump(root / "library.json", [{"id": "study", "type": "article-journal", "title": "Barrier Placement in a Synthetic Dock",
                                  "volume": "2", "issue": "3", "article-number": "00012", "DOI": "10.5555/simulated-dock",
                                  "author": [{"family": "Example", "given": "Avery"}], "issued": {"date-parts": [[2025]]},
                                  "container-title": "Demonstration Reports"}])
    (root / "task.md").write_text("Correct the recovery statement and reference metadata using the supplied synthetic original.\n", encoding="utf-8")
    (root / "draft.md").write_text("# Synthetic note\n\nThe covered dock recovered 71% at week 8.\n", encoding="utf-8")
    (root / "article.txt").write_text("Barrier Placement in a Synthetic Dock\nDOI: 10.5555/simulated-dock\nVolume 7\nIssue 3\nArticle number 00012\n\nResults\nAt week 8 the covered dock recovered 47%.\nAt week 8 the uncovered dock recovered 71%.\n", encoding="utf-8")
    command("paperflow.py", "prepare", "--case", case, "--work", work)
    command("paperflow.py","search","--case",case,"--work",work,"--query","covered dock recovery week 8",
            "--limit","1","--observations")
    unit = load(work / "session.json")["units"][0]["id"]
    heading, results = load(work / "cards.json")
    decisions = load(work / "decisions.json")
    decisions["field_decisions"] = [{"record": "lib1/study", "field": "volume", "before": "2", "after": "7",
                                     "select": {"card": heading["id"], "quote": "Volume 7"}, "reason": "Check the synthetic masthead"}]
    decisions["items"] = [{"unit": unit, "action": "cite", "new": "The covered dock recovered 47% at week 8 {{cite}}.",
                           "reason": "Use the result for the covered group",
                           "links": [{"record": "lib1/study", "basis": "direct", "why": "Same group, visit and recovery metric",
                                      "evidence": [{"card": results["id"], "quote": "At week 8 the covered dock recovered 47%."}]}]}]
    dump(work / "decisions.json", decisions)
    if args.reject:
        decisions["items"][0]["links"][0]["evidence"][0]["quote"] = "At week 8 the uncovered dock recovered 71%."
        dump(work/"decisions.json",decisions)
    command("paperflow.py", "finish", "--case", case, "--work", work, "--out", out)
    command("sync.py", "verify", "--case", case, "--out", out)
    result = load(out / "result.json")
    assert result["status"] == ("partial" if args.reject else "complete")
    final = (out/"revised.md").read_text(encoding="utf-8")
    if args.reject:
        assert "71% at week 8." in final and not load(out/"evidence-index.json")["citations"]
    else:
        assert "47% at week 8 [1]." in final and "71%" not in final
    assert load(out / "library.json")[0]["volume"] == "7"
    print(json.dumps({"example": "synthetic", "editable": str(out/"revised.md")}, ensure_ascii=True))


if __name__ == "__main__":
    main()
