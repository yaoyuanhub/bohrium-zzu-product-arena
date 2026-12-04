"""Create a self-contained offline demonstration and run the normal prepare/finish entry point."""
import argparse,json,subprocess,sys
from pathlib import Path
from evidence import read,save

def demo(root):
    root.mkdir(parents=True,exist_ok=False)
    inp=root/"input"
    w=root/"work"
    out=root/"out"
    save(inp/"case.json",dict(case_id="field-demo",output_contract={"library":"path"}))
    save(inp/"task.md","整理书目。正式版刊头可用于更正卷期。")
    save(inp/"library.json",[dict(id="A",type="article-journal",title="Synthetic Test Publication",volume="2",issue="3",
        author=[dict(family="Gao")],issued={"date-parts":[[2020]]},DOI="10.9999/example")])
    save(inp/"article.txt","Synthetic Test Publication\nDOI: 10.9999/example\nVolume 7\nIssue 3")
    exe=[sys.executable,"-X","utf8","-B",str(Path(__file__).with_name("paperflow.py"))]
    common=["--case",str(inp/"case.json"),"--work",str(w)]
    subprocess.run(exe+["prepare",*common,"--mode","catalog"],check=True)
    c=json.loads(read(w/"cards.json"))[0]["id"]
    save(w/"decisions.json",dict(bindings={"article.txt":"lib1/A"},field_decisions=[
         dict(record="lib1/A",field="volume",select=dict(card=c,quote="Volume 7"),before="2",after="7",reason="Correct volume using article header."),
         dict(record="lib1/A",field="issue",select=dict(card=c,quote="Volume 7"),before="3",after="7",reason="Proposed change to check.")]))
    subprocess.run(exe+["finish",*common,"--out",str(out)],check=True)
    r=json.loads(read(out/"library.json"))[0]
    assert r["volume"]=="7" and r["issue"]=="3"
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory",type=Path)
    demo(p.parse_args().directory.resolve())
