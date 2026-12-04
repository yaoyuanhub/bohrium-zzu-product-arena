"""Find potentially uncited claims and retrieve exact, local passages for human/agent review."""
import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import heapq
import json
import math
from pathlib import Path
import re
from evidence import read, save, digest, locate
from native import projection

CITATION = re.compile(r"\[(?:\d+(?:\s*[,，;；–—-]\s*\d+)*)\]|\((?:[A-Z][^()\n]{0,65}?,\s*(?:18|19|20)\d{2}[a-z]?[^()\n]{0,35})\)|\\(?:cite|parencite|textcite)\{")
MEASURE = re.compile(r"(?<![\w.])([+-]?\d+(?:\.\d+)?)\s*(percentage\s+points?\b|percent(?:age)?\b|%|％|个百分点|个?百分点|个(?:条目|样本|病例)|例患者|名受试者|participants\b|patients\b)",re.I)
CHINESE_MEASURE = re.compile(r"(?<=[\u3400-\u9fff])([+-]?\d+(?:\.\d+)?)\s*(%|％|个百分点|个?百分点|个(?:条目|样本|病例)|例患者|名受试者)")
NAMED_MEASURE = re.compile(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)\s*(BLEU|dB|mmHg|ms|milliseconds?|days?|小时|天)(?![A-Za-z])",re.I)
LEADING_MEASURE = re.compile(r"\b(BLEU)\s+(?:score\s+(?:of\s+)?)?(\d+(?:\.\d+)?)",re.I)
EMPIRICAL = re.compile(r"研究(?:表明|发现|证实)|有研究(?:报道|显示)|显著(?:高于|低于|降低|提高|增加)|与.{1,15}(?:呈正相关|呈负相关)|\b(?:studies (?:show|suggest|found)|significantly (?:increased|decreased|higher|lower)|was associated with|outperformed)\b",re.I)
DELIMITER = re.compile(r"。|[！？；;]|[.!?](?=\s+[A-Z\u3400-\u9fff]|$)|[,，](?=\s*(?:但|而|另有|同时|whereas\b|while\b|but\b))",re.I)
HEADING = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*$")
REF_HEADING = re.compile(r"^(参考文献|引用文献|References|Bibliography)\s*[:：]?$",re.I)
STOP = set("the and was were with from among this that for are has had not between into their which results based paper".split())


def quantities(text):
    measures=[]
    for pattern in (MEASURE,CHINESE_MEASURE,NAMED_MEASURE):
        for m in pattern.finditer(text):
            unit=m[2].lower()
            if unit in ("%","％","percent","percentage"):
                unit="percent"
            elif "point" in unit or "百分点" in unit:
                unit="pp"
            measures.append((m.start(),m.end(),str(Decimal(m[1]).normalize()),unit,m[0]))
    for m in LEADING_MEASURE.finditer(text):
        measures.append((m.start(),m.end(),str(Decimal(m[2]).normalize()),m[1].lower(),m[0]))
    return sorted(set(measures))


def clauses(text, exclude=(), infer_bib=False):
    """Positions refer to the exact manuscript projection, including for repeated sentences."""
    sections=[]
    fenced=None
    bibdepth=None
    start=0
    for number,line in enumerate(text.splitlines(keepends=True),1):
        line_start=start
        start+=len(line)
        bare=line.strip()
        if bare.startswith(("~~~",chr(96)*3)):
            fence=bare[:3]
            if fenced is None or fenced==fence:
                fenced=None if fenced else fence
            continue
        if fenced or not bare:
            continue
        heading=HEADING.match(line)
        if heading:
            depth=len(heading[1])
            sections=[r for r in sections if r[0]<depth]+[(depth,heading[2])]
            if bibdepth is not None and depth<=bibdepth:
                bibdepth=None
            if infer_bib and REF_HEADING.fullmatch(heading[2]):
                bibdepth=depth
            continue
        if bibdepth:
            continue
        a=0
        for b in [m.end() for m in DELIMITER.finditer(line)] + [len(line)]:
            segment=line[a:b]
            pos=line_start+a+len(segment)-len(segment.lstrip())
            a=b
            s=segment.strip()
            if not s or any(l<=pos and pos+len(s)<=r for l,r in exclude):
                continue
            markers=list(CITATION.finditer(s))
            measures=quantities(s)
            empirical=list(EMPIRICAL.finditer(s))
            if not (markers or measures or empirical):
                continue
            highlights=[(m.start(),m.end()) for m in markers+empirical]+[(q[0],q[1]) for q in measures]
            yield dict(id=str(pos)+"-"+hashlib.sha256(s.encode()).hexdigest()[:8],
                       start=pos,end=pos+len(s),line=number,section=" / ".join(n for _,n in sections),text=s,
                       markers=[m[0] for m in markers],measures=[q[4] for q in measures],
                       highlights=sorted({(pos+x,pos+y) for x,y in highlights}))


def words(text):
    western=re.findall(r"[a-z]{2,}|\d+(?:\.\d+)?",text.casefold())
    cjk=re.findall(r"[\u3400-\u9fff]+",text)
    return {w for w in western if w not in STOP} | {s[i:i+2] for s in cjk for i in range(max(1,len(s)-1))}


class Index:
    def __init__(self,base,sources):
        self.rows=[]
        self.postings=defaultdict(list)
        for filename in dict.fromkeys(sources):
            source=read(base/filename)
            lineno=0
            page_start=0
            for page_no,page in enumerate(source.split("\f"),1):
                lines=page.splitlines(keepends=True)
                line_start=page_start
                for j,line in enumerate(lines):
                    lineno+=1
                    current=line_start
                    line_start+=len(line)
                    window=line
                    if line.strip() and len(line)<240:
                        for nxt in lines[j+1:j+3]:
                            if not nxt.strip() or len(window)+len(nxt)>480:
                                break
                            window+=nxt
                    for offset in range(0,len(line),420):
                        fragment=window[offset:offset+520]
                        quote=fragment.strip()
                        ts=words(quote)
                        if len(ts)<2:
                            continue
                        idx=len(self.rows)
                        start=current+offset+len(fragment)-len(fragment.lstrip())
                        self.rows.append(dict(file=filename,page=page_no,line=lineno,start=start,end=start+len(quote),quote=quote))
                        for t in ts:
                            self.postings[t].append(idx)
                page_start+=len(page)+1

    def search(self,text):
        scores=Counter()
        for term in words(text):
            ids=self.postings.get(term,[])
            weight=math.log1p((len(self.rows)+1)/(len(ids)+1))
            for i in ids:
                scores[i]+=weight
        return [self.rows[i] for i in heapq.nsmallest(3,scores,key=lambda i:(-scores[i],i))]


def audit_claims(text,ledger):
    excludes=[(c["final_anchor"]["start"],c["final_anchor"]["end"]) for c in ledger["changes"] if c["bibliography"]]
    citations=ledger["citation_map"]
    exceptions=ledger.get("claim_decisions",[])
    from markers import protected
    literals=protected(text) if ledger.get("kind")=="text" else []
    for item in ledger.get("accepted_literals",[]):
        if item.get("reason"):
            try:
                at=locate(text,item["text"],item)
                literals.append((at,at+len(item["text"])))
            except (ValueError,KeyError):
                pass  # The main document audit reports stale or ambiguous exceptions.
    issues=[]
    for unit in clauses(text,excludes):
        start,end=unit["start"],unit["end"]
        if any(x["start"]==start and x["end"]==end and x["text"]==unit["text"] for x in exceptions):
            continue
        if all(any(l<=a and b<=r for l,r in literals) for a,b in unit["highlights"]):
            continue
        matched=[c for c in citations if c["anchor"]["end"]>start and c["anchor"]["start"]<end and
                 (c["marker"] in unit["text"] or all(c["anchor"]["start"]<=a and b<=c["anchor"]["end"] for a,b in unit["highlights"]))]
        if not matched:
            # A visible unresolved annotation paired with a review entry is already reported.
            if any(s in unit["text"] for s in ("【待核","〔原稿编号","[source needed]","[citation needed]")) and any(
                    c["final_anchor"]["start"]<end and c["final_anchor"]["end"]>start
                    and c.get("reason") for c in ledger["changes"] if not c["bibliography"]):
                continue
            issues.append(dict(type="claim-needs-review",line=unit["line"],section=unit["section"],
                               claim=unit["text"],start=start,reason="No reviewed source or disposition for this claim in the final manuscript."))
            continue
        links=[l for c in matched for l in c["links"]]
        for _,_,num,unit_kind,display in quantities(unit["text"]):
            if unit_kind not in ("pp","percent","bleu","db","mmhg"):
                continue
            supported=False
            for link in links:
                calc=link.get("calculation") or {}
                if (unit_kind in ("pp","percent") and calc.get("kind")=={"pp":"percentage-points","percent":"relative-percent"}[unit_kind]
                        and calc.get("claim_text") and calc["claim_text"] in unit["text"]):
                    supported=True
                    break
                for proof in link["proofs"]:
                    cell=proof.get("table") or proof.get("selected_field") or {}
                    if any(q[2:4]==(num,unit_kind) for q in quantities(str(cell["value"]) if cell else proof["quote"])):
                        supported=True
                    if unit_kind=="percent" and str(cell.get("unit","")).lower() in ("percent","%","％","百分比") and str(cell.get("value","")).strip() and any(q[2:4]==(num,unit_kind) for q in quantities(str(cell["value"])+"%")):
                        supported=True
            if not supported:
                issues.append(dict(type="quantity-needs-evidence",line=unit["line"],claim=unit["text"],value=display,
                                   reason="Check value and unit against a quoted passage, table cell, or recorded calculation."))
    return issues


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case",type=Path,default=Path("/input/case.json"))
    p.add_argument("--draft",required=True)
    p.add_argument("--source",action="append",default=[],help="repeat for eligible text extracts; supply original PDF locators in the plan")
    p.add_argument("--out",type=Path,default=Path("/app/work/claim-review.json"))
    a=p.parse_args()
    base=a.case.resolve().parent
    if a.out.resolve()==base or base in a.out.resolve().parents:
        p.error("write the review queue outside the input directory")
    text,_=projection(base/a.draft)
    index=Index(base,a.source)
    units=[]
    for unit in clauses(text,infer_bib=True):
        unit.pop("highlights")
        unit["candidate_passages"]=index.search(unit["text"])
        units.append(unit)
    save(a.out,dict(case_id=json.loads(read(a.case))["case_id"],draft=a.draft,draft_sha256=digest(base/a.draft),
                    source_hashes={name:digest(base/name) for name in a.source},units=units))
    print(json.dumps(dict(review_file=str(a.out),candidates=len(units)),ensure_ascii=False))

if __name__=="__main__":
    main()

