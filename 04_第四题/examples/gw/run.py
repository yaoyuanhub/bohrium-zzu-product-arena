"""Reproduce the public example. The output folder is the only required argument."""
import sys
from pathlib import Path
here = Path(__file__).resolve().parent
sys.path.insert(0, str(here.parents[1] / "scripts"))
from materials import index_files, read_json, write_json, write_file
from compile_claims import compile_draft
from graphs import export_nquads
from nanopub import check_contract
from replay import replay

out = Path(sys.argv[1])
index = index_files([here/"excerpt.txt"], here)
ledger = compile_draft(read_json(here/"draft.json"), index)
case = read_json(here/"case.json")
result = {key:ledger[key] for key in case["output_contract"]}
write_json(out/"result.json", result)
write_json(out/"ledger.json", ledger)
write_file(out/"nanopubs.nq", export_nquads(ledger))
errors, _ = check_contract(case, read_json(out/"result.json"))
report = replay(ledger, here)
write_json(out/"replay.json", report)
if errors or report["errors"] or ledger["audit"]["rejected"]:
    raise SystemExit(2)
print("Example complete:", len(ledger["claims"]), "claims,", report["checked_text_links"], "replayed links.")

