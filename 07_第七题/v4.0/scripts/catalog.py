"""Round-trippable catalog exports, file discovery and bibliography-only delivery."""
import json
from pathlib import Path
import re
from urllib.parse import quote,unquote
from evidence import digest,read,save,Sources
from identity import reconcile,year
from library import records
from formatting import build

RIS={"article-journal":"JOUR","book":"BOOK","chapter":"CHAP","paper-conference":"CONF","thesis":"THES","report":"RPRT","webpage":"ELEC"}
BIB={"article-journal":"article","book":"book","chapter":"incollection","paper-conference":"inproceedings","thesis":"phdthesis","report":"techreport","webpage":"online"}
FIELDS={"title":("TI","title"),"container-title":("JO","journal"),"volume":("VL","volume"),"issue":("IS","number"),
        "page":("SP","pages"),"DOI":("DO","doi"),"URL":("UR","url"),"publisher":("PB","publisher"),
        "publisher-place":("CY","address"),"language":("LA","language"),"edition":("ET","edition"),"ISBN":("SN","isbn")}


def discover(path):
    ext=path.suffix.lower()[1:]
    if ext in ("ris","bib","enw"):
        return ext
    if ext in ("txt","xml","json","nxml"):
        if path.name.casefold() in ("case.json","task.md","resources.json"):
            return None
        with path.open(encoding="utf-8-sig",errors="replace") as stream:
            top=stream.read(6000)
        if ext=="json":
            try:
                value=json.loads(read(path))
                for key in ("message","items"):
                    if isinstance(value,dict) and key in value:
                        value=value[key]
                row=value[0] if isinstance(value,list) and value else value
                if isinstance(row,dict) and ("title" in row or "DOI" in row) and any(k in row for k in ("type","author","issued","DOI")):
                    return "json"
            except (ValueError,UnicodeError):
                pass
        if re.search(r"^\s*TY  -",top,re.M):
            return "ris"
        if re.search(r"^%0\s",top,re.M):
            return "enw"
        if re.search(r"^RT\s+",top,re.M) and re.search(r"^T1\s+",top,re.M):
            return "cnki"
        if re.search(r"<(?:PubmedArticleSet|records|xml[^>]*>\s*<records)\b",top,re.I):
            return "xml"
    return None


def author_value(a):
    if a.get("literal"):
        return a["literal"]
    fam=" ".join(x for x in [a.get("non-dropping-particle"),a.get("family")] if x)
    return ", ".join(x for x in [fam,a.get("suffix"),a.get("given")] if x)


def exchanges(dest,items):
    ris,bib=[],[]
    for row in items:
        key=row["id"]
        clean=lambda x:" ".join(str(x).split())
        ris.extend(["TY  - "+RIS.get(row.get("type"),"GEN"),"ID  - "+clean(key)])
        bibfields={}
        for f,(r,b) in FIELDS.items():
            if row.get(f):
                val=clean(row[f])
                ris.append(r+"  - "+val)
                bibfields["booktitle" if b=="journal" and row.get("type") in ("chapter","paper-conference") else b]=val
        if row.get("number"):
            ris.append("C7  - "+clean(row["number"]))
            bibfields["eid"]=clean(row["number"])
        for role,tag in (("author","AU"),("editor","ED")):
            names=row.get(role,[])
            if names:
                ris.extend(tag+"  - "+clean(author_value(a))+("," if a.get("literal") else "") for a in names)
                bibfields[role]=" and ".join("{"+clean(author_value(a))+"}" if a.get("literal") else clean(author_value(a)) for a in names)
        if year(row):
            ris.append("PY  - "+year(row))
            bibfields["year"]=year(row)
        ris.extend(["ER  -",""])
        def braced(s):
            return s.replace("{",r"\{").replace("}",r"\}")
        body=",\n".join("  "+b+" = {"+(v if b in ("author","editor") else braced(v))+"}" for b,v in bibfields.items())
        bib.append("@"+BIB.get(row.get("type"),"misc")+"{"+quote(key,safe="/:.-_")+",\n"+body+"\n}")
    save(dest/"references.ris","\n".join(ris))
    save(dest/"references.bib","\n\n".join(bib)+"\n")
    return ["references.ris","references.bib"]


def verify_catalog(root,ledger):
    errors=[]
    original=json.loads(read(root/"library.json"))
    expected={r["id"]:r for r in original}
    for fmt in ("ris","bib"):
        entries=list(records(read(root/("references."+fmt)),fmt))
        parsed={(unquote(k) if fmt=="bib" else k):v for k,v in entries}
        if set(parsed)!=set(expected) or len(entries)!=len(parsed):
            errors.append(fmt+" export IDs do not match the canonical library")
            continue
        for key,row in parsed.items():
            for field in (*FIELDS,"number"):
                a,b=expected[key].get(field),row.get(field)
                normalize=lambda v:re.sub(r"[\s{}\\]+","",str(v or "")).replace("–","-").casefold()
                if normalize(a)!=normalize(b):
                    errors.append(f"{fmt}: {key} {field} changed on round trip")
            for role in ("author","editor"):
                before=[normalize(author_value(a)) for a in expected[key].get(role,[])]
                after=[normalize(author_value(a)) for a in row.get(role,[])]
                if before!=after:
                    errors.append(f"{fmt}: {key} {role} identities or sequence changed on round trip")
            if year(row)!=year(expected[key]):
                errors.append(f"{fmt}: {key} year changed on round trip")
            if expected[key].get("type") in RIS and expected[key]["type"]!=row.get("type"):
                errors.append(f"{fmt}: {key} publication type changed on round trip")
    return errors


def deliver(case,base,plan,dest):
    issues=list(plan.get("review",[]))
    src=Sources(base)
    items,origins,aliases,fields,decisions=reconcile(plan,base,src,issues)
    canonical=[v for k,v in items.items() if k==aliases[k]]
    if not canonical:
        raise ValueError("No readable bibliographic records; inspect source formats and encodings.")
    csl=base/plan["csl"] if plan.get("csl") else None
    groups=[[{"canonical":r["id"]}] for r in canonical]
    _,entries=build(items,groups,plan.get("style","numeric"),issues,csl,dest)
    save(dest/"library.json",canonical)
    save(dest/"references.md","\n\n".join(v for _,v in entries)+"\n")
    names=exchanges(dest,canonical)+["references.md","library.json"]
    sources=dict(src.hashes)
    for loc in origins.values():
        sources[loc["file"]]=digest(base/loc["file"])
    if csl:
        sources[plan["csl"]]=digest(csl)
    ledger=dict(case_id=case["case_id"],kind="catalog",sources=sources,citation_map=[],changes=decisions,decisions=decisions,
                records={k:dict(canonical=aliases[k],origin=origins[k],field_sources=fields[k]) for k in items},issues=issues,
                scopes={"main":entries},style=plan.get("style","numeric"),explicit_csl=plan.get("csl"))
    for err in verify_catalog(dest,ledger):
        issues.append(dict(type="export-review",reason=err))
    ledger["artifact_hashes"]={n:digest(dest/n) for n in names}
    save(dest/"ledger.json",ledger)
    return dict(case_id=case["case_id"],status="partial" if issues else "complete",bibliography="references.md",library="library.json",
                bibtex="references.bib",ris="references.ris",sources=sources,changes=decisions,uncertainty=issues,citation_map=[],audit_log="ledger.json")

