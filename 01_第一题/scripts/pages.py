"""Page-local extraction. Native and OCR strings always retain distinct provenance."""
import importlib.util
import os
from pathlib import Path
from statistics import median
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

from layout import best_gutter, reading_order
from structure import contains_center, decorate_tables, ruled_tables, band_tables, tag_lines

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None


def available_ocr(language):
    if not fitz:
        return None
    try:
        data = fitz.get_tessdata()
        if data and all((Path(data)/(lang+".traineddata")).is_file() for lang in language.split("+")):
            return str(data)
    except (RuntimeError, OSError, AttributeError):
        pass
    return None


def symbol_glyphs(page):
    # For an unembedded Base-14 Symbol font, MuPDF's built-in font is the
    # renderer. Compare painted glyph IDs, not the PDF's encoding label.
    fonts=[f for f in page.get_fonts() if f[3]=="Symbol"]
    if not fonts or any(f[1]!="n/a" or f[2]!="Type1" for f in fonts):
        return {}
    font=fitz.Font("symb")
    candidates="ΑΒΓΔΕΖΗΘΙΚΛΜΝΞΟΠΡΣΤΥΦΧΨΩαβγδεζηθικλμνξοπρστυφχψωϑϕϖ∞∑∏∫√∂∇≈≠≤≥±×÷−∈∉∩∪⊂⊃→←↔"
    values={}
    for char in candidates:
        glyph=font.has_glyph(ord(char))
        if glyph:
            values.setdefault(glyph,[]).append(char)
    mapped={}
    for span in page.get_texttrace():
        if span["font"]!="Symbol":
            continue
        for code,glyph,origin,box in span["chars"]:
            choices=values.get(glyph,[])
            if 0<=code<=0x10ffff and len(choices)==1 and choices[0]!=chr(code):
                mapped[tuple(round(v,2) for v in origin)]=(chr(code),choices[0],glyph)
    return mapped


def line_records(page, prefix, source="native"):
    records = []
    replacements=symbol_glyphs(page) if source=="native" else {}
    flags = fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_PRESERVE_WHITESPACE
    for block_index, block in enumerate(page.get_text("dict", flags=flags)["blocks"]):
        for line in block.get("lines", []):
            spans = line["spans"]
            text = "".join(s["text"] for s in spans)
            if not text.strip():
                continue
            records.append(dict(id=f"{prefix}-l{len(records)+1}", block=block_index+1, text=text,
                source=source, box=list(line["bbox"]), direction=line["dir"],
                size=max(s["size"] for s in spans), bold=any(s["flags"] & 16 for s in spans),
                spans=[dict(text=s["text"],font=s["font"],size=s["size"],box=s["bbox"],
                            baseline=s["origin"][1],superscript=bool(s["flags"]&1)) for s in spans]))
            if replacements:
                rec=records[-1]
                for src,span in zip(spans,rec["spans"]):
                    if src["font"]!="Symbol":
                        continue
                    key=tuple(round(v,2) for v in src["origin"])
                    # A single-glyph span gives an unambiguous correspondence.
                    match=replacements.get(key)
                    if match and src["text"]==match[0]:
                        span.update(display_text=match[1],glyph_id=match[2],method="base14_symbol_glyph")
                if any("display_text" in s for s in rec["spans"]):
                    rec["display_text"]="".join(s.get("display_text",s["text"]) for s in rec["spans"])
    return records


def ordered_lines(lines, tables):
    if not lines:
        return [], "empty"
    # Each table votes as one rectangle, so row labels cannot become columns of prose.
    table_ids = {ln["id"] for ln in lines if ln["role"]=="table_text"}
    objects = []
    seen = set()
    for ln in lines:
        if ln["id"] not in table_ids:
            objects.append(ln)
            continue
        t = next(t for t in tables if contains_center(t["box"],ln["box"]))
        if t["id"] not in seen:
            objects.append(t)
            seen.add(t["id"])
    if len(objects)>1000:
        return lines, "native_dense_page_review"
    candidate = reading_order(objects)
    # Correct native column flow has at most one left-to-right traversal per
    # region. Only replace it if a supported gutter has right-to-left jumps.
    def has_backtrack(seq):
        if len(seq)<6:
            return False
        split=best_gutter(seq)
        if split is None:
            return False
        sides=[]
        for obj in seq:
            x0,_,x1,_=obj["box"]
            sides.append(0 if x1<=split else (1 if x0>=split else None))
        return any(a==1 and b==0 for a,b in zip(sides,sides[1:]))
    if len(objects)>1:
        spatial = sorted(objects,key=lambda ob:ob["box"][1])
        height=median(ob["box"][3]-ob["box"][1] for ob in spatial)
        bottom=spatial[0]["box"][1]
        bands=[set()]
        for ob in spatial:
            if ob["box"][1]-bottom > max(36,3.5*height):
                bands.append(set())
            bands[-1].add(ob["id"])
            bottom=max(bottom,ob["box"][3])
        reordered = []
        changed = False
        for band in bands:
            native = [ob for ob in objects if ob["id"] in band]
            new = [ob for ob in candidate if ob["id"] in band]
            use = has_backtrack(native) and [ob["id"] for ob in new] != [ob["id"] for ob in native]
            reordered.extend(new if use else native)
            changed |= use
        if changed:
            objects=reordered
    else:
        changed=False
    by_table = {t["id"]:[ln for ln in lines if contains_center(t["box"],ln["box"])] for t in tables}
    ordered=[]
    for ob in objects:
        ordered.extend(by_table.get(ob["id"],[ob]))
    if len({ln["id"] for ln in ordered})!=len(lines) or len(ordered)!=len(lines):
        return lines,"native_conservation_fallback"
    return ordered, ("column_repair" if changed else "native_with_table_groups")


def ocr_region(page, box, language, data, prefix):
    # Use a raster of the unrotated page and transform actual OCR page dimensions back to points.
    rect = fitz.Rect(box)
    scale = min(3.5, 3200 / max(rect.width,rect.height))
    pix = page.get_pixmap(matrix=fitz.Matrix(scale,scale), clip=rect, colorspace=fitz.csRGB, alpha=False)
    payload=pix.pdfocr_tobytes(language=language, tessdata=data)
    with fitz.open("pdf",payload) as doc:
        ocr_page=doc[0]
        sx=(pix.width/scale)/ocr_page.rect.width
        sy=(pix.height/scale)/ocr_page.rect.height
        found=line_records(ocr_page,prefix,"ocr")
        for ln in found:
            x0,y0,x1,y1=ln["box"]
            ln["box"]=[pix.x/scale+x0*sx,pix.y/scale+y0*sy,pix.x/scale+x1*sx,pix.y/scale+y1*sy]
            # OCR font/style describes the generated overlay, not the source typeface.
            ln.pop("spans",None)
            ln.update(size=ln["size"]*sy, bold=False, language=language)
        return found


def native_page(page, pid, language, ocr_data, deadline):
    rotation=page.rotation
    if rotation:
        page.set_rotation(0)
    try:
        width,height=page.rect.width,page.rect.height
        lines=line_records(page,pid)
        native_ids=[ln["id"] for ln in lines]
        issues=[]
        images=[]
        seen_images=set()
        for info in page.get_image_info():
            r=fitz.Rect(info["bbox"]) & page.rect
            if r.is_empty or r.get_area() < 0.012 * width*height:
                continue
            key=tuple(round(v,1) for v in r)
            if key not in seen_images:
                images.append(dict(id=f"{pid}-img{len(images)+1}",box=list(r),kind="image_region"))
                seen_images.add(key)
        tag_lines(lines)
        tables=[]
        try:
            tables=ruled_tables(page,lines)
            tables+=band_tables(page,lines,tables)
        except Exception as exc:
            issues.append("table extraction: "+str(exc)[:220])
        decorate_tables(tables,lines,pid)
        regions=images or ([dict(id=pid+"-scan",box=list(page.rect))] if not lines else [])
        for image in regions:
            covered=[ln for ln in lines if contains_center(image["box"],ln["box"])]
            if len(covered)>=3 and not any("\ufffd" in ln["text"] for ln in covered):
                image["ocr"]="has_text_overlay"
                continue
            if not ocr_data or time.monotonic()>deadline:
                image["ocr"]="unavailable_or_time_budget"
                issues.append(image["id"]+": image content requires visual review")
                continue
            try:
                recovered=ocr_region(page,image["box"],language,ocr_data,image["id"])
                extra=[ln for ln in recovered if not any(contains_center(n["box"], ln["box"]) and
                           ln["text"].strip() in n["text"] for n in covered)]
                tag_lines(extra)
                lines+=extra
                image["ocr"]="review_transcription" if extra else "no_additional_text"
                image["ocr_lines"]=len(extra)
                if not lines:
                    issues.append(image["id"]+": OCR yielded no readable text")
            except Exception as exc:
                image["ocr"]="failed"
                issues.append(image["id"]+": "+str(exc)[:200])
        if any("\ufffd" in ln["text"] for ln in lines):
            issues.append("replacement character in text; compare source rendering")
        if not lines:
            issues.append("no readable lines")
        ordered,method=ordered_lines(lines,tables)
        return dict(id=pid,page=page.number+1,label=page.get_label(),rotation=rotation,
                    coordinate_system="unrotated crop, top-left, PDF points",width=width,height=height,
                    lines=ordered,native_order=native_ids,order_method=method,tables=tables,images=images,
                    issues=issues)
    finally:
        if rotation:
            page.set_rotation(rotation)


def poppler_pages(path, timeout):
    exe=shutil.which("pdftotext")
    if not exe:
        raise RuntimeError("pdftotext unavailable")
    run=subprocess.run([exe,"-bbox-layout","-enc","UTF-8",str(path),"-"],capture_output=True,timeout=timeout)
    if run.returncode:
        raise RuntimeError("pdftotext failed: "+run.stderr.decode("utf-8","replace")[-200:])
    return ET.fromstring(run.stdout).findall(".//{*}page")


def fallback_page(obj,number,pid,engine):
    lines=[]
    if engine=="poppler":
        width,height=float(obj.get("width")),float(obj.get("height"))
        for idx,block in enumerate(obj.findall(".//{*}block")):
            for node in block.findall("{*}line"):
                words=node.findall("{*}word")
                if words:
                    lines.append(dict(id=f"{pid}-l{len(lines)+1}",text=" ".join(w.text or "" for w in words),
                        source="poppler_words",block=idx+1,box=[float(node.get(k)) for k in ("xMin","yMin","xMax","yMax")]))
        tag_lines(lines)
        native_ids=[r["id"] for r in lines]
        lines,method=ordered_lines(lines,[])
        coords="Poppler displayed page, top-left, PDF points"
    else:
        width,height=float(obj.mediabox.width),float(obj.mediabox.height)
        for s in (obj.extract_text() or "").splitlines():
            if s.strip():
                lines.append(dict(id=f"{pid}-l{len(lines)+1}",text=s,source="pypdf",box=None,role="text"))
        native_ids=[r["id"] for r in lines]
        coords,method="page only","native"
    return dict(id=pid,page=number,width=width,height=height,coordinate_system=coords,lines=lines,
                native_order=native_ids,order_method=method,tables=[],images=[],
                issues=[f"{engine}: inspect tables, formulas and scans on source page"])
