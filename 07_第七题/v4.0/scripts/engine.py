"""Compile reviewed edits, then audit the emitted file against claims and source records."""
import difflib
import json
import re
import subprocess
import shutil
from collections import defaultdict
from pathlib import Path
from xml.etree.ElementTree import ParseError
from evidence import read, save, digest, locate, Sources, evidence_links
from identity import reconcile, candidates, ERRORS
from formatting import build
from native import (projection,write_docx,render_word,native_marker,bibliography,
                    write_biblatex,native_problems,protected_ranges,rendered_field_errors,note_order)
from check_case import inspect as contract_check
from triage import audit_claims
import markers as marker_tools

TOK = re.compile(r"(?<!\\)\[(?:\d+(?:\s*[,，;；–—-]\s*\d+)*)\](?!\()|\[\^[^]\n]+\]|\([^()\n]{1,60}?,\s*(?:18|19|20)\d{2}[a-z]?[^()\n]{0,90}\)")
LOAD_ERRORS=ERRORS+(ImportError, subprocess.SubprocessError, ArithmeticError,ParseError)


def plain(s,kind):
    return re.sub(r"</?sup>|\*\*|\*", "", s) if kind=="docx" else s


def span_info(row, text):
    a,b=row["final_start"],row["final_end"]
    return dict(start=a,end=b,exact=text[a:b],prefix=text[max(0,a-32):a],suffix=text[b:b+32])


def issue(kind,err,**kwargs):
    return dict(type=kind,reason=str(err),**kwargs)


def project(case,plan,full):
    result=dict(full)
    result["status"]=plan.get("status_values",{}).get(full["status"],full["status"])
    for field,source in plan.get("contract_map",{}).items():
        if field not in full:
            result[field]=result[source]
    for field,value in plan.get("contract_values",{}).items():
        result.setdefault(field,value)
    spec=case.get("output_contract")
    if isinstance(spec,dict) and spec.get("additionalProperties") is False:
        allowed=set(spec.get("properties",{}))|{"case_id"}
        result={k:v for k,v in result.items() if k in allowed}
    return result

def make(case, base, plan, dest):
    issues=list(dict(x,type=x.get("type","manual-review")) for x in plan.get("review",[]))
    src=Sources(base)
    original=base/plan["draft"]
    suffix=original.suffix.lower()
    kinds={".docx":"docx",".xml":"jats",".nxml":"jats",".tex":"tex",".md":"text",".txt":"text",".markdown":"text"}
    if suffix not in kinds:
        raise ValueError("unsupported editable draft; use a documented editable transcription")
    kind=kinds[suffix]
    text,rows=projection(original)
    protected=protected_ranges(original,rows) if kind=="docx" else []
    items,origins,aliases,fields,actions=reconcile(plan,base,src,issues)
    style=plan.get("style","gb2015")
    csl=(base/plan["csl"]) if plan.get("csl") else None
    biblatex=kind=="tex" and bool(re.search(r"\\(?:usepackage(?:\[[^\]]*\])?\{biblatex\}|addbibresource|begin\{refsection\})",text))
    bibs=plan.get("bibliographies", [plan["bibliography"]] if "bibliography" in plan else [])
    if not bibs:
        raise ValueError("declare where the bibliography belongs (old anchor or append:true)")
    patches=[]
    withheld=[]
    scope_bibs={}
    for b in bibs:
        scope=b.get("scope","main")
        if scope in scope_bibs:
            raise ValueError("duplicate bibliography scope "+scope)
        old=b.get("old","")
        start=len(text) if b.get("append") and not old else locate(text,old,b)
        scope_bibs[scope]=b
        patches.append(dict(bibliography=True,scope=scope,before=old,start=start,end=start+len(old),after=""))
    for i,mark in enumerate(plan.get("edits",[])):
        try:
            scope=mark.get("scope","main")
            if scope not in scope_bibs or not mark.get("location") or not mark.get("reason"):
                raise ValueError("need bibliography scope, location and reason")
            old,new=mark["old"],mark["new"]
            start=locate(text,old,mark)
            blocked=[(part,index) for a,b,part,index in protected if a<start+len(old) and b>start]
            if blocked:
                raise ValueError("preserved live Word field/complex paragraph: " + str(blocked))
            if new.count("{{cite}}") != int(bool(mark.get("links"))):
                raise ValueError("one citation placeholder per supported cluster")
            links=evidence_links(mark,aliases,src,plan.get("sources",{}))
            if any(l["basis"]!="direct" for l in links):
                issues.append(dict(type="limited-evidence",location=mark["location"],reasons=[l["why"] for l in links if l["basis"]!="direct"]))
            patches.append(dict(bibliography=False,scope=scope,before=old,template=new,
                                start=start,end=start+len(old),links=links,reason=mark["reason"],
                                location=mark["location"],claim=mark.get("claim",new.replace("{{cite}}","")),index=i))
        except LOAD_ERRORS as exc:
            issues.append(issue("edit-withheld",exc,index=i,location=mark.get("location"),old=mark.get("old")))
            if mark.get("old"):
                withheld.append(mark)
    if plan.get("reconcile_old") and kind in ("text","docx"):
        marker_tools.synchronize(text,plan,scope_bibs,patches,items,aliases,origins,src,issues,
                                 [(a,b) for a,b,_,_ in protected],withheld)
    elif kind in ("text","docx"):
        # A rejected anchor must not silently bind its old number to a newly numbered work.
        added=set()
        for mark in withheld:
            for hit in re.finditer(re.escape(mark["old"]),text):
                for token in re.finditer(r"\[(\d+(?:\s*[,，;；–—-]\s*\d+)*)\]",hit[0]):
                    a,b=hit.start()+token.start(),hit.start()+token.end()
                    if ((a,b) in added or any(p["start"]<b and p["end"]>a for p in patches)
                            or any(l<b and r>a for l,r,_,_ in protected)):
                        continue
                    added.add((a,b))
                    patches.append(dict(bibliography=False,scope=mark.get("scope","main"),before=token[0],
                                        after="〔原稿编号 "+token[1]+" 待核〕",start=a,end=b,location=mark.get("location"),
                                        reason="保留未成功定位的旧编号，原文末条目见 unresolved-references.md"))
    patches.sort(key=lambda r:(r["start"],r["end"]))
    if any(a["end"]>b["start"] for a,b in zip(patches,patches[1:])):
        raise ValueError("overlapping edits or bibliography extents; split them into disjoint anchors")
    by_scope=defaultdict(list)
    calls=note_order(original,rows) if kind=="docx" else []
    if kind=="text":
        for m in re.finditer(r"(?m)^\[\^([^\]\n]+)\]:[^\n]*(?:\n(?: {4}|\t)[^\n]*)*",text):
            call=re.search(re.escape("[^"+m[1]+"]")+r"(?!:)",text)
            if call:
                calls.append((m.start(),m.end(),call.start(),m.start()))
    def reading_order(p):
        pos=p["start"]
        for a,b,anchor,index in calls:
            if a<=pos<b:
                return anchor,1,index,pos
        return pos,0,0,0
    for p in patches:
        if p.get("links"):
            by_scope[p["scope"]].append(p)
    all_entries={}
    for scope,b in scope_bibs.items():
        group=sorted(by_scope[scope],key=reading_order)
        markers,entries=build(items,[m["links"] for m in group],style,issues,csl,dest)
        all_entries[scope]=entries
        notes=[]
        for i,(p,m) in enumerate(zip(group,markers),1):
            if style=="footnote" and not csl:
                if kind=="text":
                    label="cs-"+scope.encode().hex()+"-"+str(i)
                    if "[^"+label+"]" in text:
                        raise ValueError("existing footnote label collision")
                    notes.append("[^"+label+"]: "+m)
                    m="[^"+label+"]"
                elif kind!="tex":
                    raise ValueError("native footnotes require a case-specific note adapter")
            p["marker"]=native_marker(kind,scope,p["links"],m,entries,biblatex)
            if kind=="tex" and style=="footnote":
                p["marker"]="\\footnote{"+p["marker"]+"}"
        bib=next(p for p in patches if p["bibliography"] and p["scope"]==scope)
        if b.get("hold_original"):
            bib["after"]=bib["before"]
            bib["retained"]=True
            continue
        if not entries and bib["before"].strip() and not b.get("remove_all_reason"):
            bib["after"]=bib["before"]
            bib["retained"]=True
            issues.append(dict(type="original-bibliography-retained",scope=scope,
                               reason="No verified citation links in this scope. Original entries retained pending review."))
            continue
        heading=b.get("heading","")
        if not heading and kind=="text" and bib["before"].startswith("#"):
            heading=bib["before"].splitlines()[0]
        rendered=bibliography(kind,scope,entries,heading,biblatex)
        if biblatex and re.fullmatch(r"\s*\\printbibliography(?:\s*\[[^\]]*\])?\s*",bib["before"]):
            rendered=bib["before"]
        bib["after"]=("\n\n" if b.get("append") else "")+"\n\n".join(filter(None,notes+[rendered]))
    if biblatex:
        start=locate(text,r"\begin{document}",{})
        patches.append(dict(bibliography=False,before="",after="\\addbibresource{citation-sync.bib}\n",scope="main",
                            start=start,end=start,reason="register synchronized database",location="preamble"))
        patches.sort(key=lambda r:(r["start"],r["end"]))
        write_biblatex(items,all_entries,dest/"citation-sync.bib")
    if kind=="tex" and (csl or style not in ("gb2015","numeric")):
        issues.append(dict(type="tex-style-review",reason="compiled appearance is controlled by the manuscript bibliography package"))
    segments=[]
    pos=length=0
    for p in patches:
        gap=text[pos:p["start"]]
        segments.append(gap)
        length+=len(gap)
        p["final_start"]=length
        if "after" not in p:
            p["after"]=p["template"].replace("{{cite}}",p.get("marker",""))
        segments.append(p["after"])
        length+=len(plain(p["after"],kind))
        p["final_end"]=length
        pos=p["end"]
    segments.append(text[pos:])
    revised="".join(segments)
    name="revised"+suffix
    preview=None
    if kind=="docx":
        try:
            write_docx(original,dest/name,rows,patches)
            actual,_=projection(dest/name)
            if actual!="".join(plain(p,kind) if i%2 else p for i,p in enumerate(segments)):
                raise ValueError("Word text projection differs after native write")
        except LOAD_ERRORS as exc:
            shutil.copyfile(original,dest/name)
            save(dest/"proposed-revision.md",revised)
            issues.append(issue("native-write-withheld",exc,proposal="proposed-revision.md"))
            patches=[]
        try:
            preview=render_word(dest/name)
        except LOAD_ERRORS as exc:
            pdf=(dest/name).with_suffix(".pdf")
            if pdf.exists():
                pdf.unlink()
            issues.append(issue("preview-unavailable",exc))
        if preview:
            try:
                issues.extend(rendered_field_errors(dest/preview))
            except LOAD_ERRORS as exc:
                issues.append(issue("preview-text-check-unavailable",exc))
    else:
        save(dest/name,revised)
    actual,_=projection(dest/name)
    preserved={p["scope"]:p["before"] for p in patches if p.get("retained")}
    references="\n\n".join((("## "+s+"\n\n") if len(all_entries)>1 else "")+
                             preserved.get(s,"\n\n".join(v for k,v in es)) for s,es in all_entries.items())+"\n"
    save(dest/"references.md",references)
    cited={k for es in all_entries.values() for k,v in es}
    for row in origins.values():
        row["sha256"]=digest(base/row["file"])
    records={k:dict(item=row,origin=origins[k],canonical=aliases[k],cited=aliases[k] in cited,
                    field_sources=fields[k]) for k,row in items.items()}
    save(dest/"library.json",[items[k] for k in items if aliases[k]==k])
    save(dest/"changes.diff","".join(difflib.unified_diff(text.splitlines(True),actual.splitlines(True),
                                                        fromfile=original.name,tofile=name)))
    short_changes=[]
    claim_map=[]
    for p in patches:
        final=span_info(p,actual)
        change=dict(location=p.get("location","bibliography/"+p["scope"]),scope=p["scope"],before=p["before"],
                    after=p["after"],reason=p.get("reason","synchronize bibliography"),original_start=p["start"],
                    original_end=p["end"],final_anchor=final,bibliography=p["bibliography"])
        short_changes.append(change)
        if p.get("links"):
            claim_map.append(dict(location=p["location"],scope=p["scope"],claim=p["claim"],marker=plain(p["marker"],kind),
                                  anchor=final,links=p["links"]))
    dispositions=[]
    for d in plan.get("claim_decisions",[]):
        try:
            exact=d["text"]
            pos=locate(actual,exact,d)
            if not d.get("reason") or d.get("kind") not in ("author-method","nonliterature-label","case-evidence"):
                raise ValueError("provide a reason and a supported disposition")
            item=dict(kind=d["kind"],text=exact,start=pos,end=pos+len(exact),reason=d["reason"])
            if d["kind"]=="case-evidence":
                item["proof"]=src.proof(d["proof"])
            dispositions.append(item)
        except LOAD_ERRORS as exc:
            issues.append(issue("claim-decision-withheld",exc))
    hashes={**src.hashes,plan["draft"]:digest(original)}
    hashes.update({v["file"]:v["sha256"] for v in origins.values()})
    if csl:
        hashes[plan["csl"]]=digest(csl)
    ledger=dict(case_id=case["case_id"],kind=kind,manuscript=name,style=style,explicit_csl=plan.get("csl"),sources=hashes,records=records,
                decisions=actions,match_candidates=candidates(items),scopes=all_entries,citation_map=claim_map,changes=short_changes,
                accepted_literals=plan.get("noncitations",[]),claim_decisions=dispositions,issues=issues)
    issues.extend(audit(dest,ledger))
    artifacts=[name,"references.md","library.json","changes.diff"]
    unresolved=withheld or any(x["type"] in ("numbering-scope-held","unmapped-marker-candidate","native-cross-reference","native-write-withheld") for x in issues)
    if unresolved:
        recovery=["# 待核旧引文与原稿文末表","可从下列原稿上下文回查原编号。每个作用域的完整旧表保留在后。"]
        for x in issues:
            if x["type"] in ("edit-withheld","unmapped-marker-candidate","native-cross-reference","native-write-withheld"):
                recovery.extend([str(x.get("location") or x.get("type")),str(x.get("old") or x.get("text") or x.get("reason") or x)])
        for scope,b in scope_bibs.items():
            recovery.extend(["## "+scope,b.get("old") or "输入中没有原文末表，需回原稿核查。"])
        save(dest/"unresolved-references.md","\n\n".join(recovery)+"\n")
        ledger["unresolved_references"]="unresolved-references.md"
        artifacts.append("unresolved-references.md")
    artifacts += [n for n in ("citation-sync.bib","proposed-revision.md",preview) if n and (dest/n).is_file()]
    for extra in plan.get("artifacts",[]):
        target=extra["name"]
        if (Path(target).name!=target or target.startswith(".") or target in ("result.json","ledger.json")
                or (dest/target).exists() or not extra.get("reason")):
            raise ValueError("additional artifact requires a unique filename and a purpose")
        path=base/extra["file"]
        shutil.copyfile(path,dest/target)
        hashes[extra["file"]]=digest(path)
        artifacts.append(target)
    ledger["artifact_hashes"]={n:digest(dest/n) for n in artifacts}
    result=dict(case_id=case["case_id"],status="partial" if issues else "complete",manuscript=name,
                bibliography="references.md",library="library.json",citation_map=claim_map,changes=short_changes,
                uncertainty=issues,sources=hashes,audit_log="ledger.json",diff="changes.diff")
    if preview:
        result["preview"]=preview
    if unresolved:
        result["unresolved_references"]="unresolved-references.md"
    errors,notes=contract_check(case,project(case,plan,result),dest)
    if errors or notes:
        issues.append(dict(type="contract-review",errors=errors,manual=notes))
        result["status"]="partial"
    save(dest/"ledger.json",ledger)
    save(dest/"result.json",project(case,plan,result))
    return result


def audit(root,ledger):
    problems=[]
    kind=ledger["kind"]
    text,_=projection(root/ledger["manuscript"])
    if kind in ("text","docx"):
        problems.extend(audit_claims(text,ledger))
    spans=[]
    cited=defaultdict(set)
    masked=list(text)
    def mask(a,b):
        masked[a:b]=" "*(b-a)
    if kind=="text":
        for a,b in marker_tools.protected(text):
            mask(a,b)
    for p in ledger["changes"]:
        a=p["final_anchor"]
        if text[a["start"]:a["end"]]!=a["exact"] or a["exact"]!=plain(p["after"],kind):
            problems.append(dict(type="written-span-mismatch",location=p["location"]))
        if p["bibliography"]:
            scope=p["scope"]
            spans.append(scope)
            mask(a["start"],a["end"])
            if kind in ("text","docx"):
                for k,entry in ledger["scopes"][scope]:
                    if plain(entry,kind) not in a["exact"]:
                        problems.append(dict(type="missing-bibliography-entry",key=k))
    for c in ledger["citation_map"]:
        a=c["anchor"]
        marker=c["marker"]
        locs=[m.start() for m in re.finditer(re.escape(marker),text[a["start"]:a["end"]])]
        if len(locs)!=1:
            problems.append(dict(type="written-marker-mismatch",location=c["location"]))
        else:
            p=a["start"]+locs[0]
            mask(p,p+len(marker))
        cited[c["scope"]].update(l["canonical"] for l in c["links"])
        if kind in ("text","docx") and ledger["style"] in ("numeric","gb2015","superscript") and not ledger.get("explicit_csl"):
            inner=marker.replace("<sup>","").replace("</sup>","").strip("[]")
            numbers=[]
            if any(l.get("locator") for l in c["links"]):
                numbers=[int(n.split(",")[0]) for n in inner.split(";")]
            else:
                for group in inner.split(","):
                    ends=[int(x) for x in re.split("[–-]",group.strip())]
                    numbers.extend(range(ends[0],ends[-1]+1))
            reverse={}
            for key,line in ledger["scopes"][c["scope"]]:
                label=re.match(r"^\[(\d+)\]\s",line)
                if label:
                    reverse[int(label[1])]=key
            if {reverse.get(n) for n in numbers}!={l["canonical"] for l in c["links"]}:
                problems.append(dict(type="numeric-target-mismatch",location=c["location"]))
    for scope,entries in ledger["scopes"].items():
        targets=[k for k,v in entries]
        if scope not in spans or set(targets)!=cited[scope] or len(targets)!=len(set(targets)):
            problems.append(dict(type="citation-list-mismatch",scope=scope))
    for x in ledger["accepted_literals"]:
        try:
            if not x.get("reason"):
                raise ValueError("literal exception requires a reason")
            p=locate(text,x["text"],x)
            mask(p,p+len(x["text"]))
        except ERRORS as exc:
            problems.append(issue("unused-literal-exception",exc))
    if kind in ("text","docx"):
        if kind=="text":
            definitions=re.findall(r"(?m)^\[\^([^]\n]+)\]:",text)
            for label in set(definitions):
                if definitions.count(label)>1:
                    problems.append(dict(type="duplicate-footnote-label",label=label))
                matches=list(re.finditer(re.escape("[^"+label+"]"),text))
                if len(matches)<2:
                    problems.append(dict(type="orphan-footnote-definition",label=label))
                for match in matches:
                    mask(*match.span())
        for m in TOK.finditer("".join(masked)):
            problems.append(dict(type="unmapped-marker-candidate",text=m[0],start=m.start()))
    if kind in ("jats","tex"):
        try:
            bibfile=root/"citation-sync.bib"
            keys=re.findall(r"@\w+\{([^,]+),",read(bibfile)) if bibfile.is_file() else []
            problems.extend(native_problems(kind,text,keys))
        except LOAD_ERRORS as exc:
            problems.append(issue("invalid-native-document",exc))
    return problems

