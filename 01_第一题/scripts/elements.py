"""Derive traceable paragraph and equation candidates from ordered source lines."""
import re
from structure import union

SUP = str.maketrans("0123456789+-=()abcdefghijklmnoprstuvwxyz",
                    "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻ")
SUB = str.maketrans("0123456789+-=()aehijklmnoprstuvx",
                    "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ")
HAN = r"[\u3400-\u9fff\uf900-\ufaff]"


def script_display(line):
    spans = line.get("spans", [])
    if line.get("direction", [1,0])[0] < .95:
        return
    for prior, span in zip(spans,spans[1:]):
        delta = span["baseline"]-prior["baseline"]
        gap = span["box"][0]-prior["box"][2]
        raw = span.get("display_text",span["text"])
        mapping=SUB if delta>0 else SUP
        if (not raw or any(ord(ch) not in mapping for ch in raw) or
                (re.search("[a-z]",raw) and len(raw)>2) or
                not re.search(r"[\w)\]]$", prior["text"]) or span["size"]>.88*prior["size"] or
                abs(delta)<.14*prior["size"] or not -.3*prior["size"]<=gap<=.45*prior["size"]):
            continue
        span.update(display_text=raw.translate(mapping),
                    position="subscript" if delta>0 else "superscript",
                    method="adjacent smaller glyphs at shifted baseline",
                    evidence={"x_gap":gap,"baseline_delta":delta,"relative_size":span["size"]/prior["size"]})
    if any("display_text" in span for span in spans):
        line["display_text"] = "".join(span.get("display_text",span["text"]) for span in spans)


def structure_page(page):
    lines=page["lines"]
    paragraphs=[]
    for ln in lines:
        script_display(ln)
        b=ln["box"]
        same=False
        if paragraphs:
            prev=paragraphs[-1]["last"]
            a=prev["box"]
            same=(ln["role"]==prev["role"]=="text" and ln.get("block") is not None
                  and ln.get("block")==prev.get("block") and b and a
                  and ln.get("block_line",0)==prev.get("block_line",0)+1
                  and ln.get("column")==prev.get("column") and ln.get("direction")==prev.get("direction")
                  and b[1]>=a[1]-1 and b[1]-a[3]<max(8,ln.get("size",10))
                  and abs(b[0]-a[0])<30 and b[0]<a[2])
        shown = ln.get("display_text",ln["text"]).strip()
        if same:
            group=paragraphs[-1]
            prior = group["display_text"]
            join = "" if prior.endswith(("-","‐","\u00ad")) or (re.search(HAN+"$",prior) and
                    re.match(HAN,shown)) else " "
            start = len(prior)+len(join)
            group["display_text"] += join+shown
            group["members"].append(dict(line_id=ln["id"],box=b,start=start,end=start+len(shown),method=ln["source"]))
            group["line_ids"].append(ln["id"])
            group["text"]+="\n"+ln["text"]
            group["box"]=union([group["box"],b])
            group["last"]=ln
        else:
            paragraphs.append(dict(id=f'{page["id"]}-b{len(paragraphs)+1}',role=ln["role"],
                box=b,line_ids=[ln["id"]],text=ln["text"],display_text=shown,last=ln,
                members=[dict(line_id=ln["id"],box=b,start=0,end=len(shown),method=ln["source"])]))
    for group in paragraphs:
        del group["last"]
    page["blocks"]=paragraphs
    formulae=[]
    labels=[ln for ln in lines if ln["box"] and re.fullmatch(r"\s*[\(（]\s*[\w.-]+\s*[\)）]\s*",ln["text"])]
    for ln in lines:
        if ln["role"]!="formula_candidate" or ln in labels or not ln["box"]:
            continue
        spans=ln.get("spans",[])
        tokens=[{**span,"raw":span["text"],"position":span.get("position","unconfirmed"
                  if span["superscript"] else "baseline")} for span in spans]
        x0,y0,x1,y1=ln["box"]
        near=[l for l in labels if l["box"][0]>=x1 and
              abs((l["box"][1]+l["box"][3]-y0-y1)/2)<max(7,(y1-y0)*.7)]
        inline=re.search(r"\((\d+[a-z]?)\)\s*$",ln["text"])
        number=inline[0] if inline else None
        label_id=None
        label_box=None
        if near and not number:
            label=min(near,key=lambda l:l["box"][0])
            number,label_id=label["text"],label["id"]
            label_box=label["box"]
        formula_box=union([ln["box"],label_box]) if label_box else ln["box"]
        crop=[max(0,formula_box[0]-8),max(0,formula_box[1]-16),
              min(page["width"],formula_box[2]+8),min(page["height"],formula_box[3]+16)]
        formulae.append(dict(id=f'{page["id"]}-eq{len(formulae)+1}',line_id=ln["id"],box=ln["box"],
                             raw=ln["text"],display_text=ln.get("display_text",ln["text"]),tokens=tokens,
                             review=True,crop_box=crop,number_candidate=number,number_source=label_id))
    page["equations"]=formulae
    captions=[ln for ln in lines if ln["role"]=="figure_caption" and ln["box"]]
    for caption in captions:
        a=caption["box"]
        candidates=[]
        for img in page["images"]:
            x0,y0,x1,y1=img["box"]
            if (x1-x0)*(y1-y0)>.85*page["width"]*page["height"]:
                continue
            overlap=min(a[2],x1)-max(a[0],x0)
            gap=min(abs(a[1]-y1),abs(a[3]-y0))
            if overlap>=.35*min(a[2]-a[0],x1-x0) and gap<=max(85,.13*page["height"]):
                candidates.append((gap,img["id"]))
        candidates.sort()
        if candidates:
            caption["figure_regions"]=[{"id":key,"gap":gap,"review":len(candidates)>1 and
                                         candidates[1][0]-candidates[0][0]<12}
                                        for gap,key in candidates if gap-candidates[0][0]<12]
