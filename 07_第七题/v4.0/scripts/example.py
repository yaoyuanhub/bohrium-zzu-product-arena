"""Create a small synthetic tutorial under a new directory; no platform case data."""
import argparse
from pathlib import Path
from evidence import save


def example(folder):
    folder.mkdir(parents=True,exist_ok=False)
    inputs=folder/"input"
    inputs.mkdir()
    save(inputs/"case.json",dict(case_id="tutorial",output_contract=dict(case_id="string",status="string",manuscript="path",
                                                                       bibliography="path",citation_map="array",uncertainty="array")))
    save(inputs/"task.md","Edit the Markdown draft in numeric style using the supplied synthetic record and excerpt.")
    save(inputs/"draft.md","The tutorial counted two visits [9].\n\n## References\n\n[9] Old entry.\n")
    save(inputs/"items.json",[dict(id="a",type="article-journal",title="A tutorial record",author=[dict(family="Li",given="Min")],
                                    issued={"date-parts":[[2020]]},**{"container-title":"Example Journal","volume":"2","page":"4–5"})])
    save(inputs/"extract.txt","Methods. The tutorial counted two visits during the observation period.\n")
    plan=dict(draft="draft.md",libraries=[dict(ns="lib",file="items.json")],style="numeric",sources={"lib/a":["extract.txt"]},
              edits=[dict(old="The tutorial counted two visits [9].",new="The tutorial counted two visits {{cite}}.",
                          location="opening sentence",reason="replace the stale citation with its evidence",
                          links=[dict(key="lib/a",basis="direct",why="the methods report gives the visit count",
                                      proof=dict(file="extract.txt",quote="counted two visits",locator="Methods, sentence 1"))])],
              bibliography=dict(old="## References\n\n[9] Old entry."))
    save(folder/"plan.json",plan)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("new_directory",type=Path)
    parser.add_argument("--workflow",action="store_true",help="run the synthetic case through prepare and finish, including its example review")
    options=parser.parse_args()
    root=options.new_directory.resolve()
    example(root)
    if options.workflow:
        import json
        import subprocess
        import sys
        runner=[sys.executable,"-B",str(Path(__file__).with_name("paperflow.py"))]
        paths=["--case",str(root/"input/case.json"),"--work",str(root/"work")]
        subprocess.run(runner+["prepare",*paths],check=True)
        session=json.loads((root/"work/session.json").read_text(encoding="utf8"))
        card=json.loads((root/"work/cards.json").read_text(encoding="utf8"))[0]
        key=next(iter(session["catalog"]))
        save(root/"work/decisions.json",dict(bindings={"extract.txt":key},items=[
            dict(unit=session["units"][0]["id"],action="cite",reason="Replace the obsolete number with the methods source.",
                 links=[dict(record=key,why="The methods give the observation count.",evidence=[
                     dict(card=card["id"],quote="counted two visits during the observation period",same_clause=["two visits","observation period"])])])]))
        subprocess.run(runner+["finish",*paths,"--out",str(root/"output")],check=True)

