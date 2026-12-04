"""Convert reviewed passage choices into executable edits anchored to the original draft."""
import argparse
import json
from pathlib import Path
import re
from evidence import read,save,digest
from native import projection
from triage import CITATION


def default_rewrite(old,mark):
    hits=list(CITATION.finditer(old))
    if len(hits)>1:
        raise ValueError("multiple existing markers; supply the exact replacement or select a shorter old span")
    if hits:
        return old[:hits[0].start()]+mark+old[hits[0].end():]
    end=re.search(r"[。！？.!?,，;；:：]*$",old).start()
    space=" " if end and old[end-1].isascii() and not old[end-1].isspace() else ""
    return old[:end]+space+mark+old[end:]


def make_plan(casefile,inventory,baseplan,choices):
    base=casefile.parent
    if json.loads(read(casefile))["case_id"]!=inventory["case_id"] or baseplan["draft"]!=inventory["draft"]:
        raise ValueError("mismatched case or draft")
    draft=base/baseplan["draft"]
    if digest(draft)!=inventory["draft_sha256"]:
        raise ValueError("draft changed since scan; regenerate the review queue")
    text,_=projection(draft)
    units={u["id"]:u for u in inventory["units"]}
    edits=list(baseplan.get("edits",[]))
    review=list(baseplan.get("review",[]))
    hashes={}
    contents={}
    for d in choices:
        unit=units[d["unit"]]
        old=d.get("old",unit["text"])
        if not old or unit["text"].count(old)!=1:
            raise ValueError("select a unique nonempty span within the reviewed unit")
        start=unit["start"]+unit["text"].index(old)
        if not d.get("reason") or text[start:start+len(old)]!=old:
            raise ValueError("missing reason or draft anchor mismatch")
        location=(unit["section"]+" " if unit["section"] else "")+"L"+str(unit["line"])
        # Position is converted to an occurrence in the immutable draft, including identical paragraphs.
        nth=sum(1 for m in re.finditer(re.escape(old),text) if m.start()<=start)
        row=dict(old=old,occurrence=nth,location=location,scope=d.get("scope","main"),reason=d["reason"])
        links=[]
        if d.get("action","cite")=="cite":
            for choice in d["links"]:
                num=choice["passage"]
                if not isinstance(num,int) or not 1<=num<=len(unit["candidate_passages"]):
                    raise ValueError("passage is a one-based candidate number")
                candidate=unit["candidate_passages"][num-1]
                file=candidate["file"]
                key=choice["key"]
                if file not in baseplan.get("sources",{}).get(key,[]):
                    raise ValueError("selected passage is not registered to the chosen report")
                if file not in hashes:
                    hashes[file]=digest(base/file)
                    contents[file]=read(base/file)
                if hashes[file]!=inventory["source_hashes"][file]:
                    raise ValueError("source changed since scan: "+file)
                quote=choice.get("quote",candidate["quote"])
                if not quote or quote not in candidate["quote"] or not choice.get("why"):
                    raise ValueError("select a literal subquote and explain its contribution")
                positions=[m.start() for m in re.finditer(re.escape(quote),candidate["quote"])]
                local=choice.get("quote_occurrence",1 if len(positions)==1 else 0)
                if not isinstance(local,int) or not 1<=local<=len(positions):
                    raise ValueError("repeated subquote inside candidate; specify quote_occurrence")
                pos=candidate["start"]+positions[local-1]
                actual=contents[file]
                if actual[pos:pos+len(quote)]!=quote:
                    raise ValueError("candidate position does not match original source")
                nth=sum(1 for m in re.finditer(re.escape(quote),actual) if m.start()<=pos)
                proof=dict(file=file,quote=quote,locator=choice.get("locator") or "text line "+str(candidate["line"]),
                           sha256=hashes[file],occurrence=nth)
                for field in ("original","original_sha256","table","geometry"):
                    if field in choice:
                        proof[field]=choice[field]
                link=dict(key=key,basis=choice.get("basis","direct"),why=choice["why"],proof=proof)
                if choice.get("citation_locator"):
                    link["locator"]=choice["citation_locator"]
                links.append(link)
            if not links:
                raise ValueError("citation needs a reviewed, registered source")
            marker="{{cite}}"
        elif d["action"]=="review":
            if not d.get("next_step"):
                raise ValueError("give the next action for the unresolved claim")
            marker=d.get("note") or "【待核："+d["reason"]+"】"
            review.append(dict(location=location,claim=old,reason=d["reason"],next_step=d["next_step"]))
        else:
            raise ValueError("action must be cite or review")
        row["new"]=d["new"] if "new" in d else default_rewrite(old,marker)
        row["links"]=links
        edits.append(row)
    return dict(baseplan,edits=edits,review=review)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case",type=Path,default=Path("/input/case.json"))
    for name in ("queue","base-plan","choices","out"):
        p.add_argument("--"+name,type=Path,required=True)
    args=p.parse_args()
    case=args.case.resolve()
    if case.parent in args.out.resolve().parents or args.out.resolve() in [p.resolve() for p in (args.queue,args.base_plan,args.choices)]:
        p.error("save to a new plan path in the work directory")
    try:
        result=make_plan(case,*(json.loads(read(f)) for f in (args.queue,args.base_plan,args.choices)))
        save(args.out,result)
        print(json.dumps({"plan":str(args.out),"edits":len(result["edits"])}))
    except (OSError,ValueError,KeyError,TypeError,IndexError) as exc:
        p.exit(2,"Cannot build the reviewed plan: "+str(exc)+"\n")

