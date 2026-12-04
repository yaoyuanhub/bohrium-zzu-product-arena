"""Page-local extraction. Native and OCR strings always retain distinct provenance."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

from layout import reorder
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
        data = os.environ.get("TESSDATA_PREFIX") or fitz.get_tessdata()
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
        for line_index, line in enumerate(block.get("lines", []), 1):
            spans = line["spans"]
            text = "".join(s["text"] for s in spans)
            if not text.strip():
                continue
            records.append(dict(id=f"{prefix}-l{len(records)+1}", block=block_index+1, block_line=line_index, text=text,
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


def ordered_lines(lines, tables, width=None):
    if not lines:
        return [], "empty", []
    by_table = {t["id"]:[] for t in tables}
    objects, seen, marginal = [], set(), []
    for line in lines:
        if line["role"] in {"running_header","running_footer","page_number"}:
            marginal.append(line)
            continue
        table = next((t for t in tables if line["role"]=="table_text" and
                      contains_center(t["box"],line["box"])), None)
        if table:
            by_table[table["id"]].append(line)
            if table["id"] not in seen:
                objects.append(table)
                seen.add(table["id"])
        else:
            objects.append(line)
    if len(objects)>1000:
        return lines,"native_dense_page_review",[]
    ordered, columns, issues, evidence = reorder(objects,width or max(1,max(line["box"][2] for line in lines)))
    expanded = []
    for item in ordered:
        placement = columns.get(item["id"])
        for line in by_table.get(item["id"],[item]):
            if placement:
                line["column"] = placement
            expanded.append(line)
    expanded.extend(marginal)
    if len(expanded)!=len(lines) or {ln["id"] for ln in expanded}!={ln["id"] for ln in lines}:
        return lines,"native_conservation_fallback",[]
    method = "column_repair" if [x["id"] for x in ordered]!=[x["id"] for x in objects] else "native_flow"
    if issues:
        method += ": " + "; ".join(issues)
    return expanded,method,evidence

def overlap_axes(a, b):
    return all(min(a[i+2], b[i+2])-max(a[i], b[i]) > .5*min(a[i+2]-a[i], b[i+2]-b[i]) for i in (0,1))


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
            ln.update(size=ln["size"]*sy, bold=False, language=language, confidence=None)
            ln["block"] = f'{prefix}-{ln["block"]}'
        return found


def native_page(page, pid, language, ocr_data, deadline, ocr_mode="auto"):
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
        has_native=any(ln["text"].strip() for ln in lines)
        marks=page.get_bboxlog() if not has_native else []
        # Native pages often contain plots or photographs. OCR only likely
        # scans, large raster inserts, or pages where the text layer is damaged.
        surface=width*height
        regions = [image for image in images if has_native and
                   fitz.Rect(image["box"]).get_area() >= .18*surface]
        damaged = [ln for ln in lines if "\ufffd" in ln["text"]]
        if not has_native and marks:
            regions = [dict(id=pid+"-scan",box=list(page.rect),kind="page_review_region")]
        elif damaged:
            from structure import union

            box = fitz.Rect(union([ln["box"] for ln in damaged]))
            box = (box + (-4,-4,4,4)) & page.rect
            regions.append(dict(id=pid+"-damaged",box=list(box),kind="damaged_text_region"))
        images.extend(region for region in regions if region not in images)
        for image in regions:
            covered=[ln for ln in lines if contains_center(image["box"],ln["box"])]
            if sum(len(ln["text"].strip()) for ln in covered) >= 45 and not any("\ufffd" in ln["text"] for ln in covered):
                image["ocr"]="has_text_overlay"
                continue
            if not ocr_data or time.monotonic()>deadline:
                reason = ("disabled" if ocr_mode=="off" else "time_budget" if ocr_data else
                          "language_data_missing")
                image["ocr"]=reason
                issues.append(f'{image["id"]}: OCR {reason} ({language}); inspect original page')
                continue
            try:
                recovered=ocr_region(page,image["box"],language,ocr_data,image["id"])
                extra=[ln for ln in recovered if not any(ln["text"].strip()==n["text"].strip() and
                           overlap_axes(n["box"], ln["box"]) for n in covered)]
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
        ocr_ids=[ln["id"] for ln in lines if ln["source"]=="ocr"]
        if has_native:
            content_kind="native_with_ocr" if ocr_ids else "native"
        elif ocr_ids:
            content_kind="scanned_ocr"
        elif not marks:
            content_kind="blank"
        elif any(mark[0]=="fill-image" for mark in marks):
            content_kind="image_only"
        else:
            content_kind="unknown"
        if not lines and content_kind!="blank":
            issues.append("no readable lines")
        tag_lines(lines, height)
        tables=[]
        try:
            native = [ln for ln in lines if ln["source"]=="native"]
            tables=ruled_tables(page,native)
            tables+=band_tables(page,native,tables)
            decorate_tables(tables,lines,pid)
        except Exception as exc:
            issues.append("table extraction: "+str(exc)[:220])
            tables=[]
            tag_lines(lines,height)
        return dict(id=pid,page=page.number+1,label=page.get_label(),rotation=rotation,
                    coordinate_system="unrotated crop, top-left, PDF points",width=width,height=height,
                    lines=lines,native_order=native_ids,order_method="pending_document_layout",tables=tables,images=images,
                    coverage=dict(kind=content_kind,native_lines=len(native_ids),ocr_lines=len(ocr_ids)),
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
                        source="poppler_words",block=idx+1,block_line=len(lines)+1,box=[float(node.get(k)) for k in ("xMin","yMin","xMax","yMax")]))
        tag_lines(lines)
        native_ids=[r["id"] for r in lines]
        method="pending_document_layout"
        coords="Poppler displayed page, top-left, PDF points"
    else:
        width,height=float(obj.mediabox.width),float(obj.mediabox.height)
        for s in (obj.extract_text() or "").splitlines():
            if s.strip():
                lines.append(dict(id=f"{pid}-l{len(lines)+1}",text=s,source="pypdf",box=None,role="text"))
        native_ids=[r["id"] for r in lines]
        coords,method="page only","native"
    return dict(id=pid,page=number,width=width,height=height,rotation=None,label=None,coordinate_system=coords,lines=lines,
                native_order=native_ids,order_method=method,tables=[],images=[],
                coverage=dict(kind="native" if lines else "unknown",native_lines=len(lines),ocr_lines=0),
                issues=[f"{engine}: inspect tables, formulas and scans on source page"])
