"""Track bibliographic field origins and validate proposed changes against the particular field."""
import json
import re
import unicodedata
from xml.etree import ElementTree as ET
from library import bib_entries, tagged, doi, norm

CORE = {"title","author","editor","issued","container-title","volume","issue","page","number",
        "DOI","type","publisher","publisher-place","edition","language","URL","ISBN","article-number"}
TAGS = {"title":"TI T1 T","author":"AU A1 A","editor":"ED A2 E","issued":"PY Y1 D","container-title":"JO JF T2 JA J B",
        "volume":"VL V","issue":"IS N","page":"SP P EP","number":"C7","DOI":"DO R","type":"TY 0","publisher":"PB I",
        "publisher-place":"CY C","edition":"ET 7","language":"LA G","URL":"UR U","ISBN":"SN @"}
BIB = {"author":"author","editor":"editor","title":"title","container-title":"booktitle journal","issued":"year",
       "volume":"volume","issue":"number","page":"pages","number":"eid","DOI":"doi","publisher":"publisher",
       "publisher-place":"address","edition":"edition","language":"language","URL":"url","ISBN":"isbn","type":"entry-type"}
CNKI = {"title":"T1","author":"A1","issued":"YR","container-title":"JF","volume":"VO","issue":"IS",
        "page":"SP OP","DOI":"DO","type":"RT","publisher":"PB","URL":"UL","language":"LA"}
ENDXML={"title":"titles/title","container-title":"titles/secondary-title","author":"contributors/authors/author",
        "issued":"dates/year","volume":"volume","issue":"number","page":"pages","DOI":"electronic-resource-num",
        "type":"ref-type","publisher":"publisher","URL":"urls/related-urls/url"}
PUBXML={"title":".//Article/ArticleTitle","author":".//Article/AuthorList/Author","container-title":".//Journal/Title",
        "issued":".//JournalIssue/PubDate/Year","volume":".//JournalIssue/Volume","issue":".//JournalIssue/Issue",
        "page":".//Pagination/MedlinePgn","DOI":".//ArticleId[@IdType='doi']"}
LABELS={"volume":r"volume|vol\.?|卷(?:号)?","issue":r"issue|期(?:号)?","number":r"article\s*(?:number|no\.?)|文章号",
        "page":r"pages?|pp\.?|页码","DOI":"DOI","title":"title|题名","container-title":"journal|期刊",
        "edition":"edition|版次","publisher":"publisher|出版者","type":"type|文献类型","URL":"URL|网址"}

def json_rows(value):
    prefix=""
    for key in ("message","items"):
        if isinstance(value,dict) and key in value:
            value=value[key]
            prefix+="/"+key
    return list(enumerate(value)) if isinstance(value,list) else [(None,value)],prefix

def descriptors(raw,fmt,rows):
    """One group per original record, with exact source paths or tags for every available core field."""
    if fmt=="json":
        data,prefix=json_rows(json.loads(raw))
        for (n,obj),(_,record) in zip(data,rows):
            p=prefix+("/"+str(n) if n is not None else "")
            group={}
            for f in CORE & record.keys():
                candidates={"issued":["issued","published","published-print","published-online"],"number":["number","article-number"]}.get(f,[f])
                key=next((k for k in candidates if obj.get(k) is not None),None)
                if key is not None:
                    group[f]=(p+"/"+key.replace("~","~0").replace("/","~1"),obj[key])
            yield group
        return
    if fmt in ("xml","pubmed","endnote-xml"):
        root=ET.fromstring(raw)
        nodes=root.findall(".//PubmedArticle")
        path,mapping=("PubmedArticle",PUBXML) if nodes else ("record",ENDXML)
        nodes=nodes or root.findall(".//record")
        for n,node in enumerate(nodes,1):
            group={}
            for f,query in mapping.items():
                found=node.findall(query)
                if f=="issued" and not found and path=="PubmedArticle":
                    query=".//JournalIssue/PubDate/MedlineDate"
                    found=node.findall(query)
                if found:
                    values=[e.attrib.get("name") if f=="type" and "name" in e.attrib else "".join(e.itertext()) for e in found]
                    group[f]=(f"{path}[{n}]/{query}",values if len(values)>1 else values[0])
            yield group
        return
    if fmt=="bib":
        data=[dict(d,**{"entry-type":t}) for _,t,d in bib_entries(raw)]
        mapping=BIB
    elif fmt in ("ris","enw"):
        data=list(tagged(raw,fmt))
        mapping=TAGS
    elif fmt in ("cnki","refworks"):
        data=[]
        for k,val in re.findall(r"(?m)^([A-Z][A-Z0-9])\s+([^\n]+)",raw):
            if k=="RT": data.append({})
            if data: data[-1].setdefault(k,[]).append(val.strip())
        mapping=CNKI
    else:
        yield from ({} for _ in rows)
        return
    for index,(d,(key,item)) in enumerate(zip(data,rows),1):
        group={}
        for f,tags in mapping.items():
            used=[t for t in tags.split() if d.get(t)]
            if f!="page" or "EP" not in used and "OP" not in used:
                used=used[:1]
            if used and f in item:
                def label(t):
                    if fmt=="bib": return t
                    n=len(d[t]) if isinstance(d[t],list) else 1
                    return t+("[1]" if n==1 else f"[1..{n}]")
                loc=f"{key if fmt=='bib' else index}/"+"+".join(label(t) for t in used)
                group[f]=(loc,d[used[0]] if len(used)==1 else {t:d[t] for t in used})
        yield group

def equivalent(field,a,b):
    if isinstance(a,(list,dict)) or isinstance(b,(list,dict)):
        return a==b
    if a is None or b is None:
        return a is b
    if field=="DOI":
        return doi(a)==doi(b)
    def canonical(v):
        s=" ".join(unicodedata.normalize("NFC",str(v)).split())
        return re.sub(r"[-–—]+","-",s) if field=="page" else s
    return canonical(a)==canonical(b)

def same_report(target,source):
    if target.get("type") and source.get("type") and target["type"]!=source["type"]:
        return False
    if target.get("DOI") and source.get("DOI"):
        if doi(target["DOI"])!=doi(source["DOI"]):
            return False
        return bool(target.get("title") and source.get("title") and norm(target["title"])==norm(source["title"]))
    return all(target.get(f) and target[f]==source.get(f) for f in ("title","type","issued","author","container-title","volume")) and any(
        target.get(f) and target[f]==source.get(f) for f in ("page","number"))

def quoted_value(field,quote,known_people=()):
    if field=="author":
        byline=re.fullmatch(r"(?is)\s*(?:publisher byline(?:\s*\(in display order\))?|authors?|作者)\s*[:：]\s*(.+?)\s*",quote)
        if not byline or not known_people: raise ValueError("require a labelled byline and known, unambiguous author identities")
        def display(p):
            return " ".join(str(p.get(k,"")) for k in ("given","non-dropping-particle","family","suffix")).strip() if not p.get("literal") else p["literal"]
        index={norm(display(a)):a for a in known_people}
        names=[norm(x) for x in re.split(r"\s*[|；;]\s*",byline[1])]
        if len(index)!=len(known_people) or len(names)!=len(index) or set(names)!=set(index):
            raise ValueError("byline differs from a permutation of the known author identities")
        return [index[n] for n in names]
    conventional=re.match(r"^\s*[^\n;:]{2,100}?\s+(?:19|20)\d{2}\s*;\s*(\d+)(?:\(([\w-]+)\))?\s*:\s*[A-Za-z\d][\w-]*[.\s]",quote)
    if conventional and field in ("volume","issue") and conventional[1 if field=="volume" else 2]:
        return conventional[1 if field=="volume" else 2]
    # APS masthead: the article identifier is distinct from the footer's article-page suffix.
    mast=re.search(r"(?im)^\s*(?:PRL|Phys(?:ical)?\.?\s+Rev(?:iew)?\.?\s+Lett(?:ers)?\.?)\s+(\d+),\s*(\d{6})\s*\((?:19|20)\d{2}\)",quote)
    if field in ("volume","number") and mast and len(re.findall(r"\(\d{4}\)",quote))==1:
        return mast[1 if field=="volume" else 2]
    label=LABELS.get(field)
    if field=="number": label+=r"|article(?=\s+\d)"
    if not label:
        raise ValueError("use a typed original record to confirm "+field)
    if field in {"volume","issue","number","page"}:
        token=r"[A-Za-z0-9]+(?:[-–—.][A-Za-z0-9]+)*"
    elif field=="DOI":
        token=r"10\.\d{4,9}/\S+"
    else:
        token=r"[^\n;；]+"
    vals=[v.strip().strip('"') for v in re.findall(r"(?<!\w)(?:"+label+r")(?=\s|[:：=])\s*[:：=]?\s*("+token+r")",quote,re.I)]
    if field=="DOI": vals=[v.rstrip(".,;。") for v in vals]
    if len(set(vals))!=1:
        raise ValueError("selected passage must state one labeled value for "+field)
    return vals[0]

def resolve(witness,key,field,items,origins,plan,sources):
    if isinstance(witness,str):
        owner,sep,role=witness.rpartition("#")
        compatible=role==field or (field=="number" and role=="article-number" and items[key].get("type")=="article-journal")
        if not sep or not compatible or owner not in origins or role not in origins[owner]["field_locations"]:
            raise ValueError("unknown witness or wrong bibliographic field: "+witness)
        if owner!=key and not same_report(items[key],items[owner]):
            raise ValueError("field witness belongs to a different or unconfirmed version")
        rec=origins[owner]
        field_info=rec["field_locations"][role]
        return field_info["value"],dict(file=rec["file"],source_key=owner,field=field,source_field=role,sha256=rec["sha256"],**field_info)
    if not isinstance(witness,dict):
        raise ValueError("invalid field witness")
    if "receipt" in witness:
        name=witness["receipt"]
        if name not in plan.get("registry_receipts",{}):
            raise ValueError("registry receipt not in the prepared case")
        from library import records
        from evidence import digest
        if digest(sources.base/name)!=plan["registry_receipts"][name]:
            raise ValueError("registry receipt fingerprint mismatch")
        raw=sources.source(name)
        rows=list(records(raw,"json"))
        matches=[(r,ds) for (_,r),ds in zip(rows,descriptors(raw,"json",rows))
                 if same_report(items[key],r) and field in ds]
        if len(matches)!=1:
            raise ValueError("receipt does not identify exactly one edition and field")
        r,ds=matches[0]
        loc,raw_value=ds[field]
        return r[field],dict(file=name,sha256=sources.hashes[name],source_key=key,field=field,
                             locator=loc,raw=raw_value,value=r[field],registry=True)
    fname=witness["file"]
    bindings=[k for k,files in plan.get("sources",{}).items() if fname in files]
    if bindings!=[key]:
        raise ValueError("field witness must be explicitly bound to this single publication")
    proof=sources.proof(witness)
    suffix=sources.source(fname)[proof["end"]:]
    if (field in ("volume","issue","page","number","DOI") and proof["quote"][-1:].isalnum()
            and re.match(r"^(?:[\w/-]|[.–—][A-Za-z0-9])",suffix)):
        raise ValueError("selected quotation cuts a field value short")
    quoted_dois={doi(v.rstrip(".,;。")) for v in re.findall(r"\b10\.\d{4,9}/[^\s<>\]]+",proof["quote"],re.I)}
    if field!="DOI" and items[key].get("DOI") and quoted_dois and quoted_dois!={doi(items[key]["DOI"])}:
        raise ValueError("publication identifier in the quoted source contradicts the target")
    people=items[key].get("author",[]) if field=="author" else []
    value=quoted_value(field,proof["quote"],people)
    return value,dict(proof,field=field,value=value,source_key=key,**({"known_people":people} if people else {}))

def revision(fix,items,origins,plan,sources):
    key=fix.get("record",fix.get("key"))
    field=fix["field"]
    legacy="proof" in fix and "select" not in fix
    reason=fix.get("reason") or ((fix.get("proof") or {}).get("locator") if legacy else None)
    if (legacy and field=="page" and not items[key].get("page") and not fix.get("before")
            and items[key].get("type")=="article-journal" and re.search(r"(?i)\barticle\s+(?:number\s+)?\d",fix["proof"]["quote"])
            and not re.search(r"(?i)\bpages?\b",fix["proof"]["quote"])):
        field="number"
        reason=(reason or "")+" (legacy page proposal describes an article number; keep pages separate)"
    if field=="article-number":
        if items[key].get("type")!="article-journal":
            raise ValueError("article-number requires an identified journal article")
        field="number"
    if field not in CORE or not reason:
        raise ValueError("supply a supported bibliographic field and editorial reason")
    before=items[key].get(field)
    if legacy and fix["field"]!=field and before is not None and not equivalent(field,before,fix.get("after")):
        raise ValueError("legacy page proposal disagrees with existing article number")
    old_field=fix["field"] if legacy and fix["field"]!=field else field
    if "before" in fix and items[key].get(old_field)!=fix["before"]:
        raise ValueError("metadata precondition mismatch")
    selected=fix.get("select",fix.get("proof"))
    if selected is None:
        raise ValueError("supply a field witness")
    value,proof=resolve(selected,key,field,items,origins,plan,sources)
    after=fix.get("after",value)
    if after is None or not equivalent(field,value,after):
        raise ValueError("evidence value differs from requested "+field)
    additional=[]
    for witness in fix.get("corroborate",[]):
        observed,extra=resolve(witness,key,field,items,origins,plan,sources)
        if not equivalent(field,observed,after):
            raise ValueError("corroborating source disagrees on "+field)
        additional.append(extra)
    return dict(key=key,field=field,before=before,after=doi(after) if field=="DOI" else after,reason=reason,requested_field=fix["field"],
                proof=proof,corroboration=additional,action="correct")


def decision_rows(ledger,library):
    rows=[]
    history=ledger.get("decisions",[])
    for item in library:
        key=item["id"]
        rec=ledger["records"][key]
        for f in sorted(CORE & item.keys()):
            owner=rec["field_sources"].get(f,key)
            row=dict(record_id=key,field=f,before=item[f],after=item[f],action="carried",
                     witnesses=[],reason="Value from the supplied bibliographic record.")
            if isinstance(owner,dict):
                action=next((d for d in reversed(history) if d.get("field") in (f,owner.get("field")) and d.get("proof")==owner),{})
                row.update(before=action.get("before"),action="verified" if equivalent(f,action.get("before"),item[f]) else "corrected",
                           witnesses=[owner,*action.get("corroboration",[])],reason=action.get("reason",""))
            else:
                o=ledger["records"][owner]["origin"]
                loc=o["field_locations"].get(f)
                if loc:
                    row["witnesses"]=[dict(file=o["file"],sha256=o["sha256"],source_key=owner,field=f,**loc)]
                    if key!=owner:
                        row.update(action="inherited",reason="Field retained from the merged edition.",before=rec["origin"]["field_locations"].get(f,{}).get("value"))
                    elif f=="DOI" and loc["raw"]!=item[f]:
                        row.update(action="normalized",before=loc["raw"])
                else:
                    row.update(action="inferred",reason="Derived during import; no explicit source field.")
            rows.append(row)
    return rows


def suggestions(items,origins,documents,cards):
    """Show bounded, first-page candidates for version-bound publications, never auto-accept."""
    owner={d["source"]:d["binding"] for d in documents if d.get("binding")}
    found={}
    for c in cards:
        key=owner.get(c["original"])
        if not key or c["kind"]!="text" or c.get("page") not in (None,1) or c["start"]>5000: continue
        for f in ("DOI","volume","issue","number","page"):
            try: v=quoted_value(f,c["quote"])
            except ValueError: continue
            current=items[key].get(f)
            st="agrees" if equivalent(f,v,current) else "missing" if current is None else "conflicts"
            rk=key,f,st,str(v)
            suggestion=dict(record=key,field=f,select=dict(card=c["id"]),after=v,reason="Review the publication header before accepting.")
            group=found.setdefault(rk,dict(status=st,record=key,field=f,current=current,candidate=v,
                input_locator=origins[key]["field_locations"].get(f,{}).get("locator"),examples=[],decision=suggestion))
            if len(group["examples"])<2:
                group["examples"].append(dict(source=c["original"],card=c["id"],page=c["page"],quote=c["quote"][:220]))
    return sorted(found.values(),key=lambda d:(d["status"]=="agrees",d["record"],d["field"]))


def verify_fields(root,base,ledger):
    from evidence import read,digest
    from library import load_library,records
    exported=json.loads(read(root/"library.json"))
    originals_by_id={r["id"]:r for r in exported}
    actual={(r["id"],f):r[f] for r in exported for f in CORE & r.keys()}
    seen=set()
    errors=[]
    parsed={}
    def path(n):
        return base/n if (base/n).is_file() else root/ledger.get("source_snapshots",{}).get(n,n)
    for row in ledger["field_decisions"]:
        key,f=row["record_id"],row["field"]
        pair=key,f
        if pair in seen or pair not in actual or not equivalent(f,row["after"],actual[pair]):
            errors.append(f"{key} {f}: exported value differs from decision")
        seen.add(pair)
        if not row["witnesses"] and row["action"]!="inferred":
            errors.append(f"{key} {f}: missing witness")
        for w in row["witnesses"]:
            name=w["file"]
            wf=w.get("field")
            compatible=wf==f or (wf=="number" and f=="article-number" and originals_by_id[key].get("type")=="article-journal")
            if not compatible or w.get("sha256")!=ledger["sources"].get(name):
                errors.append(f"{key} {f}: wrong field or fingerprint")
                continue
            if "quote" in w:
                text=read(path(name))
                if text[w["start"]:w["end"]]!=w["quote"]:
                    errors.append(f"{key} {f}: source passage changed")
                value=quoted_value(wf,w["quote"],w.get("known_people",[]))
            elif w.get("registry"):
                raw=read(path(name))
                rs=list(records(raw,"json"))
                hits=[r[wf] for (_,r),ds in zip(rs,descriptors(raw,"json",rs)) if wf in ds and ds[wf][0]==w["locator"] and ds[wf][1]==w["raw"]]
                value=hits[0] if len(hits)==1 else None
            else:
                owner=w["source_key"]
                o=ledger["records"][owner]["origin"]
                namespace=owner.split("/",1)[0]
                ck=name,namespace
                if ck not in parsed:
                    spec=dict(file=str(path(name)),ns=namespace,format=o["format"],encoding=o["encoding"])
                    parsed[ck]=load_library([spec],base)[1]
                hit=parsed[ck].get(owner,{}).get("field_locations",{}).get(w.get("source_field",wf),{})
                value=hit.get("value") if hit.get("locator")==w["locator"] and hit.get("raw")==w["raw"] else None
            if value is None or not equivalent(f,value,row["after"]):
                errors.append(f"{key} {f}: original source does not support the exported field")
    # Reopen the human-readable bibliography and the native BibLaTeX file as separate artifacts.
    reftext=read(root/"references.md")
    from native import rid
    native_bib=root/"citation-sync.bib"
    native_rows=dict(records(read(native_bib),"bib")) if native_bib.is_file() else None
    originals=originals_by_id
    for scope,entries in ledger.get("scopes",{}).items():
        at=0
        for k,line in entries:
            pos=reftext.find(line,at)
            if pos<0:
                errors.append(f"{scope}/{k}: entry absent or out of order in the written bibliography")
            else: at=pos+len(line)
            item=originals.get(k,{})
            # A native citation database must preserve the role even when the style suppresses it.
            if native_rows is not None:
                native=native_rows.get(rid(scope,k),{})
                for role in ("volume","issue","page","number"):
                    if role=="number" and item.get("type")!="article-journal": continue
                    if not equivalent(role,item.get(role),native.get(role)):
                        errors.append(f"{scope}/{k}: native bibliography changed {role}")
            if item.get("type")=="article-journal" and not ledger.get("explicit_csl") and item.get("number") and not item.get("page"):
                # Test the locator in the publication segment; ignore a coincidental match inside a DOI.
                segment=re.split(r"https?://|\bdoi\s*:",line,flags=re.I)[0]
                num=re.escape(str(item["number"])).replace(r"\-",r"[-–—]")
                pattern=(r"\bArticle\s+" if ledger.get("style")=="apa7" else r":\s*")+num+r"(?=[.,\s]|$)"
                if not re.search(pattern,segment,re.I):
                    errors.append(f"{scope}/{k}: displayed journal article identifier differs from {item['number']}")
    if seen!=set(actual):
        errors.append("field decision coverage differs from exported library")
    return errors
