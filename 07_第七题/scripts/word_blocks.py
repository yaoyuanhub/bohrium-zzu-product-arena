"""Inspect DOCX text blocks or apply reviewed local patches, retaining the original package."""
import argparse
import copy
import json
import re
from pathlib import Path
from zipfile import ZipFile
from lxml import etree as ET

NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
def w(name):
    return "{%s}%s" % (NS,name)

def paragraphs(doc):
    return list(doc.iter(w("p")))

def paragraph_text(p):
    return "".join(n.text or "" for n in p.iter(w("t")) if next(n.iterancestors(w("p")),None) is p)

def doc_parts(z):
    return [n for n in z.namelist() if re.fullmatch(r"word/(document|footnotes|endnotes|header\d+|footer\d+)\.xml",n)]

def xml(z,name):
    return ET.fromstring(z.read(name),parser=ET.XMLParser(resolve_entities=False,no_network=True))

def fragments(replacement):
    sup, bold, italic = False,False,False
    for token in re.split(r"(<sup>|</sup>|\*\*|\*)",replacement):
        if token=="<sup>":
            sup=True
        elif token=="</sup>":
            sup=False
        elif token=="**":
            bold=not bold
        elif token=="*":
            italic=not italic
        elif token:
            yield token,sup,bold,italic
    if sup or bold or italic:
        raise ValueError("unclosed formatting markup")

def make_run(template, text, sup=False,bold=False,italic=False):
    run = ET.Element(w("r"))
    props = template.find(w("rPr"))
    if props is not None:
        run.append(copy.deepcopy(props))
    if sup or bold or italic:
        props = run.find(w("rPr"))
        if props is None:
            props = ET.SubElement(run,w("rPr"))
        for tag,active,value in [("vertAlign",sup,"superscript"),("b",bold,"1"),("i",italic,"1")]:
            if active:
                existing = props.find(w(tag))
                if existing is None:
                    existing = ET.SubElement(props,w(tag))
                existing.set(w("val"),value)
    content = ET.SubElement(run,w("t"))
    content.set("{http://www.w3.org/XML/1998/namespace}space","preserve")
    content.text = text
    return run

def rewrite(p,patch):
    original = paragraph_text(p)
    if patch["before"] != original:
        raise ValueError("paragraph snapshot differs from original")
    runs = list(p.findall(w("r")))
    if (any(c.tag not in (w("pPr"),w("r")) for c in p)
            or any(c.tag not in (w("rPr"),w("t")) for run in runs for c in run)):
        raise ValueError("complex Word block: preserve fields, hyperlinks, tracked changes, breaks or drawings via native adapter")
    edits=[]
    for rep in patch["replacements"]:
        old = rep["old"]
        if not old or "\n" in rep["new"]:
            raise ValueError("patch one nonempty single-paragraph anchor at a time")
        hits = [m.start() for m in re.finditer(re.escape(old),original)]
        nth = rep.get("occurrence",1 if len(hits)==1 else 0)
        if not 1<=nth<=len(hits):
            raise ValueError("missing or ambiguous Word anchor: "+old)
        start=hits[nth-1]
        edits.append((start,start+len(old),rep["new"]))
    edits.sort()
    if any(a[1]>b[0] for a,b in zip(edits,edits[1:])):
        raise ValueError("overlapping Word patches")
    spans=[]
    at=0
    for run in runs:
        text="".join(t.text or "" for t in run.findall(w("t")))
        spans.append((at,at+len(text),run))
        at+=len(text)
    def original_runs(start,end):
        for a,b,run in spans:
            l,r=max(a,start),min(b,end)
            if l<r:
                yield copy.deepcopy(run) if (l,r)==(a,b) else make_run(run,original[l:r])
    output=[]
    prev=0
    for start,end,new in edits:
        output.extend(original_runs(prev,start))
        template=next(run for a,b,run in spans if a<=start<b)
        output.extend(make_run(template,*f) for f in fragments(new))
        prev=end
    output.extend(original_runs(prev,len(original)))
    for run in runs:
        p.remove(run)
    p.extend(output)

def process(source,plan,destination):
    if destination.exists():
        raise ValueError("destination already exists")
    with ZipFile(source) as z:
        if plan is None:
            rows=[]
            for part in doc_parts(z):
                for index,p in enumerate(paragraphs(xml(z,part)),1):
                    rows.append({"part":part,"paragraph":index,"before":paragraph_text(p)})
            destination.write_text(json.dumps(rows,ensure_ascii=False,indent=2),encoding="utf-8")
            return
        trees={}
        applied=set()
        for patch in plan:
            part, index = patch["part"],patch["paragraph"]
            if part not in doc_parts(z) or (part,index) in applied:
                raise ValueError("unknown part or repeated paragraph")
            if part not in trees:
                trees[part]=xml(z,part)
            blocks=paragraphs(trees[part])
            if not 1<=index<=len(blocks):
                raise ValueError("unknown paragraph")
            rewrite(blocks[index-1],patch)
            applied.add((part,index))
        with ZipFile(destination,"x") as out:
            for entry in z.infolist():
                data = ET.tostring(trees[entry.filename],encoding="UTF-8",xml_declaration=True) if entry.filename in trees else z.read(entry.filename)
                out.writestr(entry,data)
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("source",type=Path)
    p.add_argument("destination",type=Path)
    p.add_argument("--plan",type=Path,help="JSON patch array; omit to export block inventory")
    args=p.parse_args()
    process(args.source,json.loads(args.plan.read_text(encoding="utf-8-sig")) if args.plan else None,args.destination)
