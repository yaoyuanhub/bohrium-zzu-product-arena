"""Build page, table, object and scan records from physical PDF geometry."""
import re
import subprocess
from time import monotonic

from ocr import scan_page, validate
from tables import (CAPTION, CONTINUES, NOTE, aliases, align_table, box_for, identifier, intersect,
                    ocr_atoms, pdf_atoms, ruled_tables, union, write_table, uncaptioned_alignment)

FORMULA = re.compile(r"(?:\(|（)([A-Z]?\d+(?:[.-]\d+)*)[)）]\s*$")
REFERENCE = re.compile(r"\b(?:fig(?:ure)?[.]?|table)\s+(?:[A-Z]?\d+(?:[.-]\d+)*[a-z]?|[IVX]+)\b|[图表]\s*\d+",re.I)


def page_objects(blocks, physical):
    return [(key,b) for key,b in blocks.items() if key.startswith(f"pdf-block:{physical}:")]


def caption_rows(native):
    return [(key,b,m) for key,b in native if (m := CAPTION.match(b["text"]))]


def native_regions(page):
    images = []
    for item in page.get_image_info():
        box = box_for(item["bbox"],page.rect)
        if (box[2]-box[0])*(box[3]-box[1]) >= .014:
            images.append(box)
    return images


def is_raster(images, words):
    fraction = max([(b[2]-b[0])*(b[3]-b[1]) for b in images]+[0])
    return (fraction >= .15 and len(words) < 65) or (fraction >= .65 and len(words)<160)


def locate_figure(page, native, object_caption, images, drawings):
    x0,_,x1,bottom = object_caption["bbox"]
    y = object_caption["bbox"][1]
    candidate_images = [bbox for bbox in images if bbox[3] <= y+.02 and bbox[3] >= y-.35
                        and bbox[0] < x1 and bbox[2] > x0]
    graphic = union(candidate_images)
    if graphic is None:
        vector_boxes = [box_for(d["rect"],page.rect) for d in drawings if
                        d["rect"].width > 2 and d["rect"].height > 2 and
                        (d["rect"].width > 12 or d["rect"].height > 12)]
        top = max([b["bbox"][3] for _,b in native if b is not object_caption and b["bbox"][3] < y-.03
                   and b["kind"] in {"paragraph","heading"} and b["bbox"][0]<x1 and b["bbox"][2]>x0]+[max(.055,y-.42)])
        graphic = union(b for b in vector_boxes if b[0] < x1 and b[2] > x0
                        and top-.02 <= b[1] < b[3] <= y+.01)
    if graphic is None:
        return {"bbox":None,"panels":{},"review":"Graphic bounds unavailable; inspect the caption's original page."}
    panels = {}
    if re.search(r"\bleft\b",object_caption["text"],re.I) and re.search(r"\bright\b",object_caption["text"],re.I):
        a,b,c,d = graphic
        middle = (a+c)/2
        panels = {"left":[a,b,round(middle,6),d],"right":[round(middle,6),b,c,d]}
    elif re.search(r"\btop\b",object_caption["text"],re.I) and re.search(r"\bbottom\b",object_caption["text"],re.I):
        a,b,c,d = graphic
        middle = (b+d)/2
        panels = {"top":[a,b,c,round(middle,6)],"bottom":[a,round(middle,6),c,d]}
    return {"bbox":graphic,"panels":panels,"review":"Check panel boundaries and symbol precision on the original." if panels else None}


def key_map(table, key):
    return key in table.get("aliases",[]) or key == table["id"]


def attach_notes(table, native, block_map, page, region, next_y):
    for key,b in native:
        if (b.get("bbox") and region[3]-.001 <= b["bbox"][1] <= min(next_y,region[3]+.115) and
                b["bbox"][2] >= region[0] and b["bbox"][0] <= region[2]
                and (NOTE.match(b["text"].strip()) or b["kind"] == "footnote")):
            b["kind"] = "footnote"
            table["notes"].append(key)
    for row in table["rows"]:
        if row["physical_page"] == page:
            for loc in row["cells"]:
                if loc:
                    block_map[loc]["notes"] = list(table["notes"])


def read_ocr(page, p, settings, deadline, cache, directory_name, region=None):
    if not settings["enabled"]:
        return {"status":"disabled","page":p}
    if settings["pages"] and p not in settings["pages"] and not region:
        return {"status":"outside_requested_range","page":p}
    left = deadline-monotonic()
    if left < 1:
        return {"status":"time_limit","page":p}
    try:
        return scan_page(page,settings,left,region=region,directory=cache,stem=directory_name)
    except subprocess.TimeoutExpired:
        return {"status":"time_limit","page":p}
    except (OSError,RuntimeError,ValueError) as exc:
        return {"status":"engine_unavailable_or_failed","page":p,"detail":str(exc)}


def add_scan_blocks(blocks, add, info, physical, printable):
    metadata = {k:v for k,v in info.items() if k not in {"lines"}}
    for ordinal,line in enumerate(info.get("lines",[]),1):
        loc = f"pdf-ocr:{physical}:l{ordinal}"
        add(blocks,loc,line["text"],"Scanned page","ocr_line",bbox=line["bbox"],physical_page=physical,
            printed_label=printable,view=info["view"],extractor_version=info["version"],ocr=metadata,
            words=line["words"],flags=["verify_ocr_symbols"] if any(w["risk"] for w in line["words"]) else [])


def segments(blocks,is_pdf=True):
    """Expose a reversible cross-page reading hint without rewriting the witness strings."""
    records = []
    for loc,b in blocks.items():
        first = b.get("continuation_from")
        if not first or first not in blocks or b["kind"] != "paragraph":
            continue
        a = blocks[first]["text"]
        right = b["text"]
        left = a.rstrip()
        if not left or not right or (not left.endswith("-") and left.endswith((".","!","?"))):
            continue
        delete = int(left.endswith("-") and right.lstrip()[:1].islower())
        separator = "" if delete else " "
        first_text = left[:-1] if delete else left
        padding = len(right)-len(right.lstrip())
        text = first_text+separator+right.lstrip()
        records.append({"id":"reading:"+loc,"text":text,"synthetic_separator":separator,
                        "parts":[{"locator":first,"start":0,"end":len(first_text),"reading_start":0},
                                 {"locator":loc,"start":padding,"end":len(right),
                                  "reading_start":len(first_text)+len(separator)}],
                        "review":"Verify paragraph continuation against the original pages."})
    return records


def enrich(path, doc, add, settings, cache=None):
    import fitz

    validate(settings)
    blocks = doc["blocks"]
    doc.update(pages={},tables={},objects=[],ocr_settings=settings)
    start = monotonic()
    last_accepted = None
    with fitz.open(path) as original:
        if original.needs_pass:
            raise ValueError("password_protected_pdf")
        for page in original:
            number = page.number+1
            key = f"pdf-page:{number}"
            whole = blocks.get(key)
            if whole is None:
                continue
            # Geometry and normalized crops share the unrotated PDF user space.
            rotation = page.rotation
            page.set_rotation(0)
            native = page_objects(blocks,number)
            images = native_regions(page)
            text_count = len(re.findall(r"\w+",whole["text"]))
            page_info = {"physical_page":number,"printed_label":whole["printed_label"],
                         "label_from_pdf":page.get_label() or None,"width_pt":page.rect.width,
                         "height_pt":page.rect.height,"rotation":rotation,"coordinate_system":"normalized unrotated top-left",
                         "native_words":text_count,"images":images,"locators":[loc for loc,_ in native]}
            doc["pages"][str(number)] = page_info
            crop = settings.get("regions",{}).get(str(number))
            scanned = not text_count or bool(images and text_count<10) or is_raster(images,re.findall(r"\w+",whole["text"]))
            info = None
            if scanned or crop:
                name = f'{doc["sha256"][:16]}-p{number:04d}'
                info = read_ocr(page,number,settings,start+settings["seconds"],cache,name,crop)
                page_info["ocr"] = info
                page_info["render_name"] = name+".png" if info.get("image_sha256") else None
                add_scan_blocks(blocks,add,info,number,whole["printed_label"])
            else:
                page_info["ocr"] = {"status":"native_text_sufficient","page":number}
            for loc,block in native:
                if block["kind"] == "paragraph" and NOTE.match(block["text"].strip()) and block["bbox"][1] > .50:
                    block["kind"] = "footnote"
                eq = FORMULA.search(block["text"].strip())
                if eq and len(block["text"]) < 220 and re.search(r"[=∑∫±√¼]",block["text"]):
                    doc["objects"].append({"id":"equation:"+eq[1].lower(),"kind":"equation","page":number,
                                           "bbox":block["bbox"],"locator":loc,"transcription":block["text"],
                                           "review":"Inspect the rendered formula and verify glyphs."})
            caps = caption_rows(native)
            for loc,b,match in caps:
                ident = identifier(match["kind"],match["id"])
                b["figure"] = ident
                if ident.startswith("figure:"):
                    shape = locate_figure(page,native,b,images,page.get_drawings())
                    doc["objects"].append({"id":ident,"aliases":aliases(ident),"kind":"figure","page":number,
                                           "locator":loc,"caption_bbox":b["bbox"],**shape})
            possible = []
            if any(identifier(m["kind"],m["id"]).startswith("table:") for _,_,m in caps) or (
                    last_accepted and last_accepted[0] == number-1) or (not images and text_count >= 20):
                native_atoms = pdf_atoms(page)
                gridded = ruled_tables(page,native_atoms)
            else:
                native_atoms, gridded = [], []
            taken = set()
            for loc,b,match in caps:
                ident = identifier(match["kind"],match["id"])
                if not ident.startswith("table:"):
                    continue
                next_y = min([other["bbox"][1] for _,other,_ in caps if other["bbox"][1]>b["bbox"][3]]+[.95])
                grid = next((i for i,r in enumerate(gridded) if i not in taken and
                             b["bbox"][3]-.012 <= r["bbox"][1] < min(next_y,b["bbox"][3]+.12) and
                             r["bbox"][2] > b["bbox"][0] and r["bbox"][0] < b["bbox"][2]),None)
                if grid is not None:
                    taken.add(grid)
                    data = gridded[grid]
                else:
                    data = align_table(native_atoms,b,next_y)
                if not data:
                    doc["objects"].append({"id":ident,"aliases":aliases(ident),"kind":"table_candidate",
                                           "page":number,"locator":loc,"bbox":b["bbox"],
                                           "review":"Caption found; column structure needs original-page inspection."})
                    continue
                possible.append((ident,loc,b["section"],data,next_y,bool(CONTINUES.search(b["text"]))))
            for i,grid in enumerate(gridded):
                if i not in taken:
                    possible.append((f"table:p{number}-{i+1}",None,whole["section"],grid,.95,False))
            if not possible and not caps and native_atoms:
                before = (doc["tables"][last_accepted[1]] if last_accepted and last_accepted[0]==number-1 else None)
                if before and before.get("column_starts") and before["headers"]:
                    x0,_,x1,_ = before["pages"][-1]["bbox"]
                    first = min((atom["bbox"][1] for atom in native_atoms if atom["bbox"][1]>.08),default=.1)
                    aligned = align_table(native_atoms,{"bbox":[x0,first-.01,x1,first-.01]},.95,follow=True)
                else:
                    aligned = uncaptioned_alignment(native_atoms)
                if aligned:
                    possible.append((f"table:p{number}-aligned",None,whole["section"],aligned,.95,False))
            if info and info.get("status")=="transcribed" and not possible:
                scanned_atoms = ocr_atoms(info)
                for ordinal,line in enumerate(info["lines"],1):
                    match = CAPTION.match(line["text"])
                    if match and identifier(match["kind"],match["id"]).startswith("table:"):
                        data = align_table(scanned_atoms,line,.95)
                        if not data:
                            box = line["bbox"]
                            data = align_table(scanned_atoms,{"bbox":[box[0],box[1],.96,box[3]]},.95)
                        if data:
                            data.update(view="tesseract-table-v1",ocr={k:v for k,v in info.items() if k!="lines"})
                            possible.append((identifier("table",match["id"]),f"pdf-ocr:{number}:l{ordinal}",
                                             "Scanned page",data,.95,bool(CONTINUES.search(line["text"]))))
            for ident,loc,section,data,next_y,continuation in possible:
                raw_cols = max(map(len,data["rows"]))
                existing = next((t for t in doc["tables"].values() if key_map(t,ident)),None)
                why = None
                if existing and continuation and existing["pages"][-1]["page"] in (number-1,number):
                    if raw_cols == existing["column_count"]:
                        ident = existing["id"]
                        why = "continued caption, same table number and column count on the adjacent page"
                    else:
                        existing["review"].append({"page":number,"issue":"Continued caption has a different column count."})
                if not loc and last_accepted and last_accepted[0]==number-1:
                    before = doc["tables"][last_accepted[1]]
                    signature = tuple(re.sub(r"\s+"," ", (c or {}).get("text","").strip().casefold())
                                      for c in data["rows"][0])
                    if raw_cols == before["column_count"] and any(tuple(h["signature"])==signature for h in before["headers"]):
                        x = data["bbox"][::2]
                        y = before["pages"][-1]["bbox"][::2]
                        if max(abs(a-b) for a,b in zip(x,y)) < .055:
                            ident = before["id"]
                            why = "adjacent page, identical repeated header and aligned table boundaries"
                version = data["ocr"]["version"] if data.get("ocr") else str(fitz.VersionBind)
                table = write_table(doc["tables"],blocks,add,ident,loc,data,number,section,version,
                                    whole["printed_label"],update=why)
                if not loc and not why:
                    table["review"].append({"page":number,"issue":"Caption unavailable; verify the inferred table boundary."})
                attach_notes(table,native,blocks,number,data["bbox"],next_y)
                last_accepted = (number,table["id"])
    for item in doc["objects"]:
        if item["kind"] not in {"figure","table_candidate"}:
            continue
        target = {v.partition(":")[2] for v in item.get("aliases",[item["id"]])}
        item["references"] = [{"page":b["physical_page"],"locator":k,"offset":[m.start(),m.end()]}
                              for k,b in blocks.items() if k.startswith("pdf-block:")
                              and k != item["locator"] and b["kind"] != "caption"
                              for m in REFERENCE.finditer(b["text"])
                              if (match := CAPTION.match(m[0])) and match["id"].casefold() in target
                              and identifier(match["kind"],match["id"]).partition(":")[0] == item["id"].partition(":")[0]]
    doc["reading_connections"] = segments(blocks)
