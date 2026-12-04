"""Locate citations in prose, recover numbered targets, and place author-ordered references."""
import re
import json
from evidence import locate
from library import norm,doi

NUM=re.compile(r"(?<!\\)\[(\d+(?:[ \t]*[,，;；–—-][ \t]*\d+)*)\]")
GUARD=re.compile(r"(?ms)^(?P<fence>\x60{3,}|~{3,})[^\n]*\n.*?(?:^(?P=fence)[ \t]*(?:\n|$)|\Z)|(?P<tick>\x60+)[^\n]*?(?P=tick)|(?<!\\)\$\$.*?(?<!\\)\$\$|(?<!\\)\$(?:\\.|[^$\n])+?(?<!\\)\$|\\\(.*?\\\)|\\\[.*?\\\]|!\[[^\]\n]*\]\([^)\n]*\)|\[[^\]\n]*\]\([^)\n]*\)|(?m:^\[\d+\]:[^\n]*)|<!--.*?-->|\\begin\{(?:equation\*?|align\*?|verbatim|lstlisting)\}.*?\\end\{(?:equation\*?|align\*?|verbatim|lstlisting)\}")
def protected(text):
    return [m.span() for m in GUARD.finditer(text)]

def numbers(s):
    out=[]
    for piece in re.split("[,，;；]",s):
        ends=list(map(int,re.split("[-–—]",piece)))
        if len(ends)>2 or ends[-1]<ends[0] or ends[-1]-ends[0]>1000:
            raise ValueError("unsupported or reversed number range")
        out.extend(range(ends[0],ends[-1]+1))
    return list(dict.fromkeys(out))

def recover(bib,items,aliases):
    mapped={}
    matches=list(re.finditer(r"(?m)^[ \t]*(?:\[(\d+)\]|(\d+)[.)])[ \t]+",bib))
    repeated=set()
    for i,m in enumerate(matches):
        label=m[1] or m[2]
        entry=bib[m.end():matches[i+1].start() if i+1<len(matches) else len(bib)].strip()
        ids={doi(x.rstrip(".,;。")) for x in re.findall(r"10\.\d{4,9}/[^\s<>\]]+",entry,re.I)}
        titles={aliases[k] for k,r in items.items() if len(norm(r.get("title","")))>=6 and norm(r["title"]) in norm(entry)}
        candidates={aliases[k] for k,r in items.items() if r.get("DOI") in ids} if ids else titles
        if (ids and (len(ids)!=1 or titles and titles!=candidates)) or len(candidates)!=1: candidates=set()
        if label in mapped: repeated.add(label)
        mapped[label]=next(iter(candidates),None)
    return {k:v for k,v in mapped.items() if k not in repeated and v}

def located_placement(text,spec):
    old=spec["quote"]
    pos=locate(text,old,spec)
    if any(a<pos+len(old) and b>pos for a,b in protected(text)):
        raise ValueError("placement overlaps protected markup")
    return pos,old

def insert(old,marker,latex=False):
    at=re.search(r"[.!?。！？,，;；]*$",old).start()
    body,punc=old[:at],old[at:]
    sep=("~" if latex else " ") if body and body[-1].isascii() and not body[-1].isspace() else ""
    return body+sep+marker+punc

def keyed(text,specs,known):
    """Keep author-specified original keys when the requested deliverable is Markdown or LaTeX source."""
    patches=[]
    log=[]
    for s in specs:
        keys=list(dict.fromkeys(s["records"]))
        if not keys or any(k not in known or not re.fullmatch(r"[\w:./+-]+",k) for k in keys):
            raise ValueError("unknown or invalid citation key")
        latex=s.get("style","pandoc")=="latex"
        if s.get("style","pandoc") not in ("pandoc","latex"): raise ValueError("choose pandoc or latex")
        marker=(r"\cite{"+",".join(keys)+"}" if latex else "["+"; ".join("@"+k for k in keys)+"]")
        expected=insert(s["quote"],marker,latex)
        try: p,old=located_placement(text,s)
        except ValueError:
            p,_=located_placement(text,dict(s,quote=expected))
            log.append(dict(start=p,marker=marker,action="already-present"))
            continue
        if text.startswith(expected,p):
            log.append(dict(start=p,marker=marker,action="already-present"))
            continue
        if re.match(r"\s*(?:\[[@\d]|~?\\cite)",text[p+len(old):]) or re.search(r"(?:\[@|\\cite\{)",old):
            raise ValueError("adjacent or existing citation needs an explicit replacement")
        patches.append((p,p+len(old),expected))
        log.append(dict(start=p,marker=marker,action="placed"))
    patches.sort()
    if any(a[1]>b[0] for a,b in zip(patches,patches[1:])): raise ValueError("overlapping placement anchors")
    for a,b,new in reversed(patches): text=text[:a]+new+text[b:]
    return text,log

def identity_link(key,origins,src):
    origin=origins[key]
    name=origin["file"]
    raw=src.source(name)
    for field in ("DOI","title","number"):
        info=origin["field_locations"].get(field)
        if not info: continue
        val=info["raw"]
        if isinstance(val,list): val=next(iter(val),"")
        if not isinstance(val,str) or not val: continue
        options=[val,json.dumps(val)[1:-1],json.dumps(val,ensure_ascii=False)[1:-1]]
        q=next((v for v in options if v in raw),None)
        if q:
            proof=src.proof(dict(file=name,quote=q,locator=f"record {origin['record']}, {info['locator']}",
                                 source_key=key,field=field,occurrence=1))
            return dict(key=key,canonical=key,basis="identity-only",why="Author's existing citation or explicit placement identifies this publication; scientific support was not established.",proofs=[proof])
    raise ValueError("cannot locate the original bibliographic identity")

def synchronize(text,plan,scope_bibs,patches,items,aliases,origins,src,issues,extra_protected,withheld=()):
    """Number only when every legacy marker in the affected scope is accounted for."""
    guards=protected(text)
    bibspans=[(p["start"],p["end"]) for p in patches if p["bibliography"]]
    for literal in plan.get("noncitations",[]):
        if literal.get("reason"):
            a=locate(text,literal["text"],literal)
            guards.append((a,a+len(literal["text"])))
    mapping={}
    bounds={}
    frozen=set(plan.get("held_scopes",[]))|{m.get("scope","main") for m in withheld if NUM.search(m.get("old",""))}
    for scope in frozen:
        issues.append(dict(type="numbering-scope-held",scope=scope,reason="A rejected citation edit includes an old number."))
    for scope,b in scope_bibs.items():
        mapping[scope]=recover(b.get("old",""),items,aliases)
        for n,k in plan.get("old_labels",{}).get(scope,{}).items():
            old=mapping[scope].get(str(n))
            if k not in aliases or old and aliases[k]!=old:
                raise ValueError("explicit old label conflicts with identified publication")
            mapping[scope][str(n)]=aliases[k]
        if len(scope_bibs)==1: bounds[scope]=(0,len(text))
        elif b.get("body"):
            a=locate(text,b["body"],b.get("body_selector",{}))
            bounds[scope]=(a,a+len(b["body"]))
    generated=[]
    for hit in NUM.finditer(text):
        a,b=hit.span()
        if any(l<b and r>a for l,r in guards+bibspans): continue
        scopes=[s for s,(l,r) in bounds.items() if l<=a and b<=r]
        overlapping=[p for p in patches if not p["bibliography"] and p["start"]<b and p["end"]>a]
        if overlapping and all(hit[0] not in p.get("template",p.get("after","")) for p in overlapping):
            continue
        try:
            if len(scopes)!=1: raise ValueError("supply a unique body extent for this bibliography scope")
            scope=scopes[0]
            if any(l<b and r>a for l,r in extra_protected): raise ValueError("old number inside protected Word content")
            if overlapping: raise ValueError("old marker survives a text edit without a confirmed record")
            keys=list(dict.fromkeys(mapping[scope][str(n)] for n in numbers(hit[1])))
            links=[identity_link(k,origins,src) for k in keys]
            generated.append(dict(bibliography=False,scope=scope,before=hit[0],template="{{cite}}",start=a,end=b,
                                  links=links,reason="Recover old citation identity and number in final reading order.",
                                  location=f"L{text.count(chr(10),0,a)+1} offset {a}",claim=text[max(0,text.rfind("\n",0,a)+1):b],index=-1))
        except (ValueError,KeyError) as exc:
            frozen.update(scopes or scope_bibs)
            issues.append(dict(type="numbering-scope-held",location=f"offset {a}",marker=hit[0],scopes=scopes or list(scope_bibs),
                               reason="Cannot map this original citation unambiguously: "+str(exc)))
    patches.extend(generated)
    blocked=[p for p in patches if not p["bibliography"] and p["scope"] in frozen and
             (p.get("links") or NUM.search(p["before"]) or NUM.search(p.get("template","")))]
    patches[:]=[p for p in patches if p not in blocked]
    for s in frozen & scope_bibs.keys():
        scope_bibs[s].pop("remove_all_reason",None)
        scope_bibs[s]["hold_original"]=True
    if blocked:
        issues.append(dict(type="deferred-citation-edits",locations=[p["location"] for p in blocked],reason="Original numbering scope retained intact."))
    for p in generated:
        if p["scope"] not in frozen:
            issues.append(dict(type="limited-evidence",location=p["location"],reason="Original bibliography establishes identity only."))

if __name__=="__main__":
    import argparse
    from pathlib import Path
    from evidence import read,save
    from library import records
    p=argparse.ArgumentParser(description="Place original citekeys in quoted manuscript sentences. Writes a separate manuscript and audit.")
    for name in ("draft","library","plan","out"): p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    if a.out.resolve() in {v.resolve() for v in (a.draft,a.library,a.plan)}: p.error("use a separate output")
    known={k for k,_ in records(read(a.library),a.library.suffix[1:].lower())}
    edited,log=keyed(read(a.draft),json.loads(read(a.plan)),known)
    save(a.out,edited)
    save(a.out.with_name(a.out.name+".audit.json"),log)
