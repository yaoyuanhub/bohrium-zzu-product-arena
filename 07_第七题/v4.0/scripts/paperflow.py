"""Start a citation case from original files, review its evidence cards and deliver the editable result."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
import catalog
import registry
from bind import default_rewrite
from documents_index import extract,visual_excerpt
from evidence import digest,read,save,Sources,locate
from identity import reconcile,year
from native import projection
from retrieval import Search,units,match_source,compact
from sync import run,output_lock,verify

BIBHEAD=re.compile(r"(?im)^(?P<level>#{1,6})?[ \t]*(?:参考文献|引用文献|references|bibliography)[：:]?[ \t]*$")
EXT={".pdf",".txt",".md",".markdown",".xml",".nxml",".docx",".json",".csv",".tsv"}
EDITABLE={".md",".markdown",".txt",".docx",".tex",".xml",".nxml"}


def load(path):
    return json.loads(read(path))


def pathsafe(inp,target):
    if target==inp or inp in target.parents or target in inp.parents:
        raise ValueError("Use separate input, work and output directories.")


def bibliography(text,suffix):
    if suffix==".tex":
        found=list(re.finditer(r"\\begin\{thebibliography\}.*?\\end\{thebibliography\}|\\printbibliography(?:\[[^\]]+\])?",text,re.S))
    elif suffix in (".xml",".nxml"):
        found=list(re.finditer(r"<ref-list\b[^>]*>.*?</ref-list>",text,re.S))
    else:
        found=list(BIBHEAD.finditer(text))
    if len(found)>1:
        return None,[]
    if not found:
        return ({"append":True} if suffix in (".md",".markdown",".txt") else None),[]
    match=found[0]
    start,end=match.span()
    if suffix not in (".tex",".xml",".nxml"):
        level=len(match["level"] or "#")
        nexthead=re.search(r"(?m)^#{1,"+str(level)+r"}[ \t]+\S",text[end:])
        end=end+nexthead.start() if nexthead else len(text)
        end=len(text[:end].rstrip())
    return dict(old=text[start:end]),[(start,end)]


def select_draft(files,name,mode):
    if name:
        return name
    if mode=="catalog":
        return None
    potential=[n for n in files if Path(n).suffix.lower() in EDITABLE]
    named=[n for n in potential if re.search(r"draft|manuscript|work稿|底稿|初稿|讲义|稿件|工作稿|待修",Path(n).stem,re.I)]
    if len(named)==1:
        return named[0]
    if len(potential)==1 and (mode=="edit" or Path(potential[0]).suffix.lower() in (".md",".docx",".tex")):
        return potential[0]
    if mode=="edit" or len(named)>1:
        raise ValueError("identify the manuscript with --draft; candidates: "+", ".join(potential))
    return None


def catalog_summary(items,aliases,origins):
    return {k:dict(canonical=aliases[k],title=v.get("title"),year=year(v),DOI=v.get("DOI"),type=v.get("type"),
                   first_authors=v.get("author",[])[:2],original={f:x for f,x in origins[k].items() if f!="field_locations"}) for k,v in items.items()}


def prepare(casefile,work,args):
    base=casefile.parent
    case=load(casefile)
    task=read(base/"task.md") if (base/"task.md").exists() else ""
    allfiles=[p for p in sorted(base.rglob("*")) if p.is_file() and not p.is_symlink() and p not in (casefile,base/"task.md")]
    specs=[]
    remaining=[]
    diagnostics=[]
    receipt_paths={q.resolve() for q in args.registry}
    for path in allfiles:
        if path.resolve() in receipt_paths:
            continue
        name=path.relative_to(base).as_posix()
        fmt=catalog.discover(path)
        if fmt:
            specs.append(dict(file=name,format=fmt,ns="lib"+str(len(specs)+1)))
        else:
            remaining.append(name)
    draft=select_draft(remaining,args.draft,args.mode)
    if args.mode=="catalog" and args.draft:
        raise ValueError("--draft conflicts with a catalog-only task")
    mode="edit" if draft else "catalog"
    if not draft and args.mode=="auto" and (not specs or not re.search(r"转换|导出|书目|bibliograph|export|library",task,re.I)):
        raise ValueError("choose --mode catalog for a library-only task, or supply --draft with the identified or newly authored editable manuscript")
    style_request=" ".join(str(case.get(k,"")) for k in ("style","citation_style","bibliography_style"))+" "+task
    detected="apa7" if re.search(r"\bAPA\b|APA\s*格式",style_request,re.I) else "gb2015" if re.search(r"7714|国标",style_request) else "numeric"
    plan=dict(mode=mode,libraries=specs,style=args.style or detected,sources={},edits=[],review=[],reconcile_old=True)
    styles=[n for n in remaining if Path(n).suffix.lower()==".csl"]
    named=[n for n in styles if Path(n).name.casefold() in style_request.casefold()]
    selected=named if named else styles
    if len(selected)==1:
        plan["csl"]=selected[0]
    elif len(selected)>1 or re.search(r"APA\s*(?:第\s*)?[六6]|7714[^\d]{0,4}(?:2005|2025)",style_request,re.I):
        plan["review"].append(dict(type="style-selection",reason="Confirm the requested style/version and set plan.csl to the matching style file."))
    src=Sources(base)
    items,origins,aliases,fields,decisions=reconcile(plan,base,src,diagnostics)
    summary=catalog_summary(items,aliases,origins)
    save(work/"fields-index.json",{k+"#"+f:dict(file=o["file"],locator=v["locator"],value=v["value"])
                                   for k,o in origins.items() for f,v in o["field_locations"].items()})
    files=[n for n in remaining if n!=draft and Path(n).name.casefold()!="resources.json" and Path(n).suffix.lower() in EXT]
    if args.source:
        files=list(dict.fromkeys(args.source))
    cards=[]
    documents=[]
    for fname in files:
        try:
            doc=extract(base,fname,work)
        except (OSError,ValueError,ImportError,RuntimeError,subprocess.SubprocessError,ParseError,BadZipFile) as exc:
            diagnostics.append(dict(type="unreadable-source",source=fname,reason=str(exc)))
            continue
        cards.extend(doc["cards"])
        matched=match_source(doc["head"],items)
        keys=sorted({aliases[k] for k,_ in matched})
        paths=sorted({c["file"] for c in doc["cards"]})
        if len(keys)==1:
            plan["sources"].setdefault(keys[0],[]).extend(paths)
        documents.append(dict(source=fname,sha256=doc["sha256"],binding=keys[0] if len(keys)==1 else None,candidates=matched,
                              card_count=len(doc["cards"]),warnings=doc["warnings"],files=paths))
    hints=load(args.aliases) if args.aliases else {}
    spans=[]
    original_sha=None
    u=[]
    if draft:
        draftpath=base/draft
        text,_=projection(draftpath)
        original_sha=digest(draftpath)
        bib,spans=bibliography(text,draftpath.suffix.lower())
        plan["draft"]=draft
        if bib:
            plan["bibliography"]=bib
        else:
            diagnostics.append(dict(type="bibliography-boundary",reason="supply bibliography or bibliographies in plan-base.json before finishing"))
        search=Search(cards,hints)
        u=units(text,spans)
        for index,unit in enumerate(u):
            unit["previous"]=u[index-1]["text"][-120:] if index else ""
            unit["following"]=u[index+1]["text"][:120] if index+1<len(u) else ""
            unit["candidates"]=search.find(unit["text"],unit["section"])
    allhash={str(n):digest(base/n) for n in [casefile.name,*[s["file"] for s in specs],*[n for n in files if (base/n).is_file()]]}
    identity,receipts=registry.check(items,aliases,documents,args.registry,args.check_doi,max(0,args.doi_limit),work)
    receipt_names={k:(Path(k).relative_to(base).as_posix() if Path(k).is_relative_to(base) else k) for k in receipts}
    for entry in identity:
        for witness in entry.get("receipts",[]):
            witness["receipt"]=receipt_names[witness["receipt"]]
    receipts={receipt_names[k]:v for k,v in receipts.items()}
    allhash.update(receipts)
    plan.update(identity_checks=identity,registry_receipts=receipts)
    required_identity=bool(re.search(r"真实性|虚构|编造|核验.{0,5}(?:DOI|条目)|verify.{0,14}(?:DOI|existence)",task,re.I))
    for row in identity:
        if row["status"] in ("identifier-review","metadata-conflict","metadata-incomplete","lookup-unconfirmed","lookup-deferred") or (required_identity and row["status"]=="library-only"):
            plan["review"].append(dict(type="publication-identity",key=row["record"],reason=row["status"],evidence=row.get("receipts",[])))
    plan["review"].extend(d for d in diagnostics if d.get("type")=="unreadable-source")
    for doc in documents:
        if doc["warnings"]:
            plan["review"].append(dict(type="source-page-review",source=doc["source"],reason="; ".join(doc["warnings"])))
    if (base/"task.md").exists():
        allhash["task.md"]=digest(base/"task.md")
    if draft:
        allhash[draft]=original_sha
    from field_evidence import suggestions
    field_review=suggestions(items,origins,documents,cards)
    save(work/"field-review.json",field_review)
    state=dict(case_id=case["case_id"],mode=mode,draft=draft,inputs=allhash,documents=documents,
               catalog=summary,identity_decisions=decisions,identity_checks=identity,diagnostics=diagnostics,contract=case.get("output_contract"),units=u)
    save(work/"session.json",state)
    save(work/"cards.json",cards)
    save(work/"plan-base.json",plan)
    if not (work/"decisions.json").exists():
        save(work/"decisions.json",dict(bindings={},field_decisions=[],items=[]))
    cardmap={c["id"]:c for c in cards}
    lines=["# Citation review",str(case["case_id"]),task,"## Records"]
    for k,v in summary.items():
        lines.append(f"- {k} → {v['canonical']} | {v['year']} | {v['title']}")
    lines.append("## Sources")
    for doc in documents:
        lines.append(f"- {doc['source']} → {doc['binding'] or 'confirm record in bindings'} | {doc['card_count']} passages")
    lines.append("## Metadata requiring judgment")
    for f in field_review:
        if f["status"]!="agrees":
            lines.append(f"- {f['record']} · {f['field']} · {f['current']} → {f['candidate']} · {f['examples'][0]['source']} · {f['examples'][0]['card']}")
    lines.append("Inspect field-review.json for header witnesses and fields-index.json for the original bibliographic values. Confirm each candidate against the original before accepting.")
    lines.extend(["## Setup issues",json.dumps(diagnostics,ensure_ascii=False),"## Manuscript"])
    for unit in u:
        lines.extend([f"### {unit['id']} · {unit['section']} · L{unit['line']}",unit["text"]])
        for key in unit["candidates"]:
            c=cardmap[key]
            excerpt=" ".join((c.get("caption","")+" "+c["quote"]).split())[:160]
            lines.append(f"- {key} | {c['original']} p.{c['page'] or '?'} | {c['kind']} | {excerpt}")
    save(work/"review.md","\n\n".join(lines)+"\n")
    return dict(mode=mode,units=len(u),records=len(summary),sources=len(documents),cards=len(cards),
                review=str(work/"review.md"),setup_issues=diagnostics)


def make_link(spec,cards,plan,base,cache):
    key=spec["record"]
    proofs=[]
    if not spec.get("why"):
        raise ValueError("state this member's contribution to the claim")
    for pick in spec["evidence"]:
        pick={"card":pick} if isinstance(pick,str) else pick
        c=cards[pick["card"]]
        if c["file"] not in plan["sources"].get(key,[]):
            raise ValueError(f"source {c['original']} is not bound to {key}")
        if c["file"] not in cache:
            path=base/c["file"]
            cache[c["file"]]=(read(path),digest(path))
        text,sha=cache[c["file"]]
        quote=pick.get("quote",c["quote"])
        rel=locate(c["quote"],quote,pick)
        pos=c["start"]+rel
        if text[pos:pos+len(quote)]!=quote:
            raise ValueError("selected passage changed; prepare again")
        for term in pick.get("must_contain",[]):
            if not compact(term) or compact(term) not in compact(quote):
                raise ValueError("scope/condition missing from selected witness: "+term)
        locator=c.get("location") or ("p."+str(c["page"]) if c["page"] is not None else "text")
        proof=dict(file=c["file"],quote=quote,locator=pick.get("locator") or locator+"; "+c["kind"]+" "+c["id"],
                   occurrence=1+sum(1 for m in re.finditer(re.escape(quote),text[:pos]) ),
                   sha256=sha,original=c["original"],original_sha256=c["original_sha256"],report_key=key)
        if c.get("box"):
            proof["page_box"]=c["box"]
        if c["page"] is not None:
            proof["page"]=c["page"]
        if c.get("page_image"):
            proof.update(page_image=c["page_image"],page_image_sha256=c["page_image_sha256"],transcription="visually reviewed")
        if pick.get("must_contain"):
            proof["required_context"]=pick["must_contain"]
        if pick.get("same_clause"):
            proof["same_clause"]=pick["same_clause"]
        if "cell" in pick:
            row,col=pick["cell"]
            matrix=load(Path(c["geometry"]))["matrix"]
            cols=[i for i,v in enumerate(matrix[0]) if v==str(col)]
            rows=[r for r in matrix[1:] if r[0]==str(row)]
            if len(rows)!=1 or len(cols)!=1:
                raise ValueError("ambiguous cell row/column")
            proof.update(quote=c["quote"],occurrence=1,geometry=c["geometry"],
                         table=dict(row=str(row),column=str(col),value=rows[0][cols[0]]))
            if pick.get("unit"):
                proof["table"]["unit"]=str(pick["unit"])
        if "field" in pick:
            from structured import select
            proof["selected_field"]=select(c,pick["field"],pick.get("where",{}))
        proofs.append(proof)
    link=dict(key=key,basis=spec.get("basis","direct"),why=spec["why"],proofs=proofs)
    for field in ("locator","calculation","previous_key","version_reason"):
        if field in spec:
            link[field]=spec[field]
    return link


def assemble(casefile,work):
    state=load(work/"session.json")
    case=load(casefile)
    if state["case_id"]!=case["case_id"]:
        raise ValueError("workspace belongs to a different case")
    base=casefile.parent
    for source,old in state["inputs"].items():
        if digest(base/source)!=old:
            raise ValueError("input changed since preparation: "+source)
    plan=load(work/"plan-base.json")
    decisions=load(work/"decisions.json")
    cards={c["id"]:c for c in load(work/"cards.json")}
    docs={d["source"]:d for d in state["documents"]}
    for source,key in decisions.get("bindings",{}).items():
        if key not in state["catalog"] or source not in docs:
            raise ValueError("unknown publication/source binding")
        doc=docs[source]
        # Move a binding explicitly, including every extracted table from that source.
        for old in plan["sources"]:
            plan["sources"][old]=[f for f in plan["sources"][old] if f not in doc["files"]]
        plan["sources"].setdefault(key,[]).extend(doc["files"])
    cache={}
    for raw in decisions.get("field_decisions",[]):
        fix=dict(raw)
        def materialize(w):
            if not isinstance(w,dict) or "card" not in w: return w
            return make_link(dict(record=fix["record"],why=fix["reason"],evidence=[w]),cards,plan,base,cache)["proofs"][0]
        try:
            fix["select"]=materialize(fix["select"])
            fix["corroborate"]=[materialize(w) for w in fix.get("corroborate",[])]
            plan.setdefault("field_decisions",[]).append(fix)
        except (ValueError,KeyError,IndexError,TypeError) as exc:
            plan["review"].append(dict(type="metadata-error",key=fix.get("record"),field=fix.get("field"),reason=str(exc)))
    if state["mode"]=="catalog":
        return plan
    if "old_labels" in decisions:
        plan["old_labels"]=decisions["old_labels"]
    units_by_id={u["id"]:u for u in state["units"]}
    text,_=projection(base/plan["draft"])
    reviewed_spans={}
    coverage=[]
    for placement in decisions.get("placements",[]):
        from markers import located_placement,insert,identity_link
        try:
            pos,old=located_placement(text,placement)
            keys=placement["records"]
            if not keys: raise ValueError("placement requires a publication")
            if not placement.get("reason"): raise ValueError("placement requires a reason")
            if placement.get("links"):
                links=[make_link(l,cards,plan,base,cache) for l in placement["links"]]
                if [l["key"] for l in links]!=keys: raise ValueError("placement records differ from evidence links")
            else:
                origin={k:v["original"] for k,v in state["catalog"].items()}
                idx=load(work/"fields-index.json")
                for key in keys:
                    origin[key]["field_locations"]={f:dict(raw=x["value"],locator=x["locator"]) for f in ("DOI","title","number")
                                                 if (x:=idx.get(key+"#"+f)) is not None}
                src=Sources(base)
                links=[identity_link(k,origin,src) for k in keys]
                for link in links:
                    plan["sources"].setdefault(link["key"],[]).append(link["proofs"][0]["file"])
            if re.search(r"\[(?:@|\d)|\\cite\{",old) or re.match(r"\s*(?:\[[@\d]|~?\\cite)",text[pos+len(old):]):
                raise ValueError("existing marker at placement; review with an explicit cite edit")
            plan["edits"].append(dict(old=old,new=insert(old,"{{cite}}"),occurrence=1+text[:pos].count(old),
                scope=placement.get("scope","main"),location=f"offset {pos}",reason=placement["reason"],links=links))
            for unit in state["units"]:
                if unit["start"]<=pos and pos+len(old)<=unit["end"]:
                    reviewed_spans.setdefault(unit["id"],[]).append((pos-unit["start"],pos+len(old)-unit["start"]))
                    coverage.append(dict(unit=unit["id"],location=f"offset {pos}",action="place",text=old,reason=placement["reason"]))
        except (ValueError,KeyError,IndexError,TypeError) as exc:
            plan["review"].append(dict(type="placement-withheld",claim=placement.get("quote"),reason=str(exc)))
    for d in decisions.get("items",[]):
        u=units_by_id[d["unit"]]
        reason=d.get("reason","").strip()
        if not reason:
            raise ValueError("missing editorial reason for "+u["id"])
        old=d.get("old",u["text"])
        within=locate(u["text"],old,d)
        start=u["start"]+within
        if text[start:start+len(old)]!=old:
            raise ValueError("stale manuscript unit")
        loc=(u["section"]+" " if u["section"] else "")+"L"+str(u["line"])
        act=d["action"]
        if act=="keep":
            if old!=u["text"]:
                raise ValueError("keep applies to the whole reviewed unit")
            if u["priority"]=="evidence":
                if d.get("kind") not in ("author-method","nonliterature-label","case-evidence"):
                    raise ValueError("for an empirical-looking unit, cite, flag, or specify a documented disposition")
                plan.setdefault("claim_decisions",[]).append(dict(text=old,kind=d["kind"],reason=reason,
                    **({"proof":d["proof"]} if "proof" in d else {})))
        else:
            try:
                links=[make_link(l,cards,plan,base,cache) for l in d.get("links",[])]
            except (ValueError,KeyError,TypeError,IndexError) as exc:
                plan["review"].append(dict(type="edit-withheld",location=loc,claim=old,reason=str(exc)))
                plan.setdefault("held_scopes",[]).extend([d.get("scope","main")] if re.search(r"\[\d",old) else [])
                continue
            if act=="cite":
                if not links:
                    raise ValueError("citation requires at least one verified witness")
                new=d["new"] if "new" in d else default_rewrite(old,"{{cite}}")
            elif act in ("uncertain","contradicted"):
                if not d.get("next_step") or links:
                    raise ValueError("give a next action for the unresolved claim; cite a corrected claim separately")
                new=d["new"] if "new" in d else default_rewrite(old,"【待核："+reason+"】")
                plan["review"].append(dict(type=act,location=loc,claim=old,reason=reason,next_step=d["next_step"]))
            elif act=="edit" and not links:
                new=d["new"]
            else:
                raise ValueError("unsupported action "+act)
            plan["edits"].append(dict(old=old,new=new,occurrence=1+sum(1 for m in re.finditer(re.escape(old),text[:start])),
                                      location=loc,scope=d.get("scope","main"),reason=reason,links=links))
        reviewed_spans.setdefault(u["id"],[]).append((within,within+len(old)))
        coverage.append(dict(unit=u["id"],text=old,location=loc,action=act,reason=reason))
    for u in state["units"]:
        spans=sorted(reviewed_spans.get(u["id"],[]))
        if not spans:
            plan["review"].append(dict(type="unit-not-reviewed",location="L"+str(u["line"]),claim=u["text"],reason="No editorial decision for "+u["id"]))
            continue
        cursor=0
        for left,right in spans+[(len(u["text"]),len(u["text"]))]:
            if left<cursor:
                raise ValueError("overlapping editorial decisions for "+u["id"])
            gap=u["text"][cursor:left].strip()
            if re.search(r"\w",gap) and compact(gap) not in {"and","but","or","以及","且","和","及","而","并"}:
                plan["review"].append(dict(type="unit-fragment-not-reviewed",location="L"+str(u["line"]),claim=gap,reason="Unreviewed part of "+u["id"]))
            cursor=right
    plan["coverage"]=coverage
    return plan


def main():
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest="cmd",required=True)
    for cmd in ("prepare","finish","search","transcribe"):
        a=sub.add_parser(cmd)
        a.add_argument("--case",type=Path,default=Path("/input/case.json"))
        a.add_argument("--work",type=Path,default=Path("/app/work/citation"))
        if cmd=="prepare":
            a.add_argument("--draft")
            a.add_argument("--style",choices=["numeric","apa7","gb2015","footnote","superscript"])
            a.add_argument("--mode",choices=["auto","edit","catalog"],default="auto")
            a.add_argument("--source",action="append",default=[])
            a.add_argument("--registry",action="append",default=[],type=Path,help="case-permitted saved Crossref REST JSON receipt")
            a.add_argument("--check-doi",action="store_true",help="look up DOI metadata online, only for tasks permitting external sources")
            a.add_argument("--doi-limit",type=int,default=12)
        if cmd=="search":
            a.add_argument("--query",default="")
            a.add_argument("--source")
            a.add_argument("--field")
            a.add_argument("--where",default="{}",help="JSON object of conditions on a single record")
            a.add_argument("--limit",type=int,default=6)
        if cmd=="transcribe":
            a.add_argument("--source",required=True)
            a.add_argument("--page",required=True,type=int)
            a.add_argument("--box",nargs=4,type=float,required=True)
            a.add_argument("--text",required=True,help="verbatim transcription checked against the original page image")
        if cmd in ("prepare","search"):
            a.add_argument("--aliases",type=Path)
        if cmd=="finish":
            a.add_argument("--out",type=Path,default=Path("/app/output"))
    a=p.parse_args()
    work=a.work.resolve()
    case=a.case.resolve()
    pathsafe(case.parent,work)
    try:
        if a.cmd=="prepare":
            work.mkdir(parents=True,exist_ok=True)
            if (work/"session.json").exists():
                raise ValueError("use a fresh work directory when preparing a new snapshot")
            result=prepare(case,work,a)
        elif a.cmd=="transcribe":
            state=load(work/"session.json")
            doc=next((d for d in state["documents"] if d["source"]==a.source),None)
            if not doc or state["inputs"].get(a.source)!=digest(case.parent/a.source):
                raise ValueError("prepare this original in the workspace first")
            card=visual_excerpt(case.parent,a.source,a.page,a.box,a.text,work)
            cards=load(work/"cards.json")
            if card["id"] not in {c["id"] for c in cards}:
                cards.append(card)
            if card["file"] not in doc["files"]:
                doc["files"].append(card["file"])
                doc["card_count"]+=1
            plan=load(work/"plan-base.json")
            if doc["binding"]:
                files=plan["sources"].setdefault(doc["binding"],[])
                if card["file"] not in files:
                    files.append(card["file"])
            save(work/"cards.json",cards)
            save(work/"session.json",state)
            save(work/"plan-base.json",plan)
            result=card
        elif a.cmd=="search":
            cards=load(work/"cards.json")
            if a.source: cards=[c for c in cards if c["original"]==a.source]
            if a.field:
                from structured import select
                where=json.loads(a.where)
                if not isinstance(where,dict): raise ValueError("--where requires a JSON object")
                result=[]
                for c in cards:
                    try: match=select(c,a.field,where)
                    except ValueError: continue
                    result.append(dict(card=c["id"],source=c["original"],**match))
                result=dict(total=len(result),matches=result[:max(1,min(a.limit,100))])
            else:
                if not a.query: raise ValueError("provide --query or --field")
                ranked=Search(cards,load(a.aliases) if a.aliases else {}).find(a.query,limit=max(1,min(a.limit,30)))
                lookup={c["id"]:c for c in cards}
                result=[lookup[k] for k in ranked]
        else:
            out=a.out.resolve()
            pathsafe(case.parent,out)
            pathsafe(work,out)
            out.parent.mkdir(parents=True,exist_ok=True)
            plan=assemble(case,work)
            path=work/"reviewed-plan.json"
            save(path,plan)
            with output_lock(out):
                result,code=run(case,path,out)
            if code:
                print(json.dumps(result,ensure_ascii=False,indent=2))
                return code
            result["verification"]=verify(case,out)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except (OSError,ValueError,TypeError,KeyError,IndexError,ImportError,ParseError,BadZipFile) as exc:
        p.exit(2,str(exc)+"\n")
    return 0

if __name__=="__main__":
    raise SystemExit(main())

