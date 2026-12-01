"""Derive traceable paragraph and equation candidates from ordered source lines."""
import re
from structure import union


def structure_page(page):
    lines=page["lines"]
    paragraphs=[]
    for ln in lines:
        b=ln["box"]
        same=False
        if paragraphs:
            prev=paragraphs[-1]["last"]
            a=prev["box"]
            same=(ln["role"]==prev["role"]=="text" and ln.get("block") is not None
                  and ln.get("block")==prev.get("block") and b and a
                  and b[1]>=a[1]-1 and b[1]-a[3]<max(8,ln.get("size",10))
                  and abs(b[0]-a[0])<30 and b[0]<a[2])
        if same:
            group=paragraphs[-1]
            group["line_ids"].append(ln["id"])
            group["text"]+="\n"+ln["text"]
            group["box"]=union([group["box"],b])
            group["last"]=ln
        else:
            paragraphs.append(dict(id=f'{page["id"]}-b{len(paragraphs)+1}',role=ln["role"],
                box=b,line_ids=[ln["id"]],text=ln["text"],last=ln))
    for group in paragraphs:
        del group["last"]
    page["blocks"]=paragraphs
    formulae=[]
    labels=[ln for ln in lines if ln["box"] and re.fullmatch(r"\s*[\(（]\s*[\w.-]+\s*[\)）]\s*",ln["text"])]
    for ln in lines:
        if ln["role"]!="formula_candidate" or ln in labels or not ln["box"]:
            continue
        spans=ln.get("spans",[])
        base=max(spans,key=lambda s:(s["size"],len(s["text"]))) if spans else None
        tokens=[]
        for span in spans:
            offset=span["baseline"]-base["baseline"]
            position="baseline"
            if span["superscript"] or (span["size"]<0.91*base["size"] and offset < -1):
                position="superscript"
            elif span["size"]<0.91*base["size"] and offset>1:
                position="subscript"
            tokens.append(dict(text=span.get("display_text",span["text"]),raw=span["text"],
                               position=position,box=span["box"]))
        x0,y0,x1,y1=ln["box"]
        near=[l for l in labels if l["box"][0]>=x1 and
              abs((l["box"][1]+l["box"][3]-y0-y1)/2)<max(7,(y1-y0)*.7)]
        inline=re.search(r"\((\d+[a-z]?)\)\s*$",ln["text"])
        number=inline[0] if inline else None
        label_id=None
        if near and not number:
            label=min(near,key=lambda l:l["box"][0])
            number,label_id=label["text"],label["id"]
        formulae.append(dict(id=f'{page["id"]}-eq{len(formulae)+1}',line_id=ln["id"],box=ln["box"],
                             raw=ln["text"],tokens=tokens,number_candidate=number,number_source=label_id))
    page["equations"]=formulae
    captions=[ln for ln in lines if ln["role"]=="figure_caption" and ln["box"]]
    for img in page["images"]:
        x0,y0,x1,y1=img["box"]
        matches=[ln for ln in captions if ln["box"][0]<x1 and ln["box"][2]>x0
                 and min(abs(ln["box"][1]-y1),abs(ln["box"][3]-y0))<80]
        if matches:
            nearest=min(matches,key=lambda ln:min(abs(ln["box"][1]-y1),abs(ln["box"][3]-y0)))
            img["caption_candidate"]=nearest["id"]
