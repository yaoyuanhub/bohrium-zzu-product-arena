"""Independently reopen the original materials and replay all saved selectors."""
import argparse
import json
from pathlib import Path
from materials import index_files, read_json


def replay(ledger, root):
    root = Path(root).resolve()
    errors, checked, visual = [], 0, 0
    files = []
    for source in ledger["sources"]:
        p = (root / source["file"]).resolve()
        p.relative_to(root)
        files.append(p)
    index = index_files(files, root)["documents"]
    for source in ledger["sources"]:
        entry = index.get(source["file"])
        if not entry or entry["sha256"] != source["sha256"]:
            errors.append({"file":source["file"], "reason":"source missing or bytes changed"})
    for claim in ledger["claims"]:
        for e in claim["evidence"]:
            try:
                doc = index[e["file"]]
                block = doc["blocks"][e["locator"]]
                if doc["sha256"] != e["source_sha256"]:
                    raise ValueError("source revision changed")
                if e["mode"] == "visual":
                    visual += 1
                    continue
                a, b = e["start"], e["end"]
                if not (0 <= a < b <= len(block) and block[a:b] == e["exact"]
                        and block[:a].endswith(e["prefix"]) and block[b:].startswith(e["suffix"])):
                    raise ValueError("quote or context differs")
                checked += 1
            except (KeyError, TypeError, ValueError) as exc:
                errors.append({"claim":claim["claim_id"], "reason":str(exc)})
    return {"checked_text_links":checked,"visual_links_require_inspection":visual,"errors":errors}


if __name__ == "__main__":
    p = argparse.ArgumentParser(__doc__)
    p.add_argument("ledger")
    p.add_argument("--root", required=True)
    a = p.parse_args()
    report = replay(read_json(a.ledger), a.root)
    print(json.dumps(report, ensure_ascii=False))
    raise SystemExit(2 if report["errors"] else 0)

