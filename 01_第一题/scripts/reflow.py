"""Assemble document evidence without changing the source lines or table cells."""
from collections import defaultdict
from pathlib import Path
from statistics import median
import json
import re
import unicodedata

from contract import read, write
from elements import structure_page
from pages import ordered_lines
from structure import CONTINUED, OBJECT_REF, object_parts
from values import UNIT, all_cells, enrich, header_cells, measurement, write_tsv


def compact(text):
    return " ".join(text.split())


def normalized(text):
    return compact(unicodedata.normalize("NFKC", text).translate(
        str.maketrans({"‐": "-", "\u00ad": "-"}))).casefold()


def anchor(line, page):
    record = {"id": line["id"], "physical_page": page["page"],
              "box": line["box"], "text": line["text"], "source": line["source"], "method": line["source"]}
    if line["source"]=="ocr":
        confidence = line.get("confidence")
        record.update(confidence=confidence,confidence_status="unknown" if confidence is None else "measured",
                      language=line.get("language"))
    return record


OCR_SUFFIX = re.compile(r"(?:[a-z]{0,5})?(?:tion|sion|tions|ment|ments|ness|able|ible|ful|less|ology|ical|ing|icity|ization|ized|ation|ity|tive|ture)$")
COMPOUND_HEADS = {"real","well","high","low","long","short","half","full","cross","non","multi","pre","post"}
COMMON_WORDS = {"time","term","based","level","order","rate","field","phase","line","page","known","scale","section"}


def ocr_word_reason(tail, head):
    left = re.search(r"\b([A-Za-z]{2,25})[\-‐\u00ad]$",tail)
    right = re.match(r"([a-z]{2,24})\b",head)
    if not left or not right:
        return None
    prefix,suffix = left[1].lower(),right[1]
    if prefix in COMPOUND_HEADS and suffix in COMMON_WORDS:
        return "recognizable English compound fragments"
    if len(prefix)>=4 and re.search(r"[aeiouy]",prefix) and OCR_SUFFIX.fullmatch(suffix):
        return "recognizable English suffix at the page turn"
    return None


def boundary_prose(line, page, side, ocr_pair):
    if line["role"]=="text":
        return True
    if not ocr_pair or line["role"]!="heading_candidate" or line.get("bold") or not line["box"]:
        return False
    text = line["text"].strip()
    inline = (bool(re.search(r"[A-Za-z][\-‐\u00ad]$",text)) if side=="left" else
              bool(re.match(r"[a-z]",text)))
    if not inline or len(re.findall(r"[^\W\d_]+",text))<3:
        return False
    box = line["box"]
    peers = [peer for peer in page["lines"] if peer["role"]=="text" and peer["box"] and
             abs(peer["box"][0]-box[0])<=.035*page["width"] and
             (0<box[1]-peer["box"][1]<=.17*page["height"] if side=="left" else
              0<peer["box"][1]-box[1]<=.17*page["height"]) and peer.get("column")==line.get("column")]
    if len(peers)<2:
        return False
    if line["source"]=="ocr":
        # OCR font size is derived from the fitted text layer. Use observed
        # glyph boxes, allowing descenders or capitals to change the height.
        return box[3]-box[1]<=1.60*median(peer["box"][3]-peer["box"][1] for peer in peers)
    return line.get("size",0)<=1.35*median(peer.get("size",0) for peer in peers)


def page_turns(pages, decisions=None):
    """Suggest visible hyphen continuations across adjacent physical pages."""
    joins = []
    for before, after in zip(pages, pages[1:]):
        decision = {"physical_pages":[before["page"],after["page"]],"status":"rejected"}
        if decisions is not None:
            decisions.append(decision)
        if after["page"] != before["page"] + 1:
            decision["reason"]="physical pages are not adjacent"
            continue
        ends = [[line for line in page["lines"] if line["role"] not in
                 {"running_header", "running_footer", "page_number"}]
                for page in (before, after)]
        if not all(ends):
            decision["reason"]="body endpoints missing after removing repeated edges"
            continue
        left, right = ends[0][-1], ends[1][0]
        decision["anchors"]=[left["id"],right["id"]]
        decision["excluded_edge_lines"]=[
            [line["id"] for line in p["lines"] if line["role"] in {"running_header","running_footer","page_number"}]
            for p in (before,after)]
        ocr_pair = any(line["source"]=="ocr" for line in (left,right))
        if (any(not line["box"] or line.get("direction",[1,0])[0]<.95 for line in (left,right)) or
                not boundary_prose(left,before,"left",ocr_pair) or
                not boundary_prose(right,after,"right",ocr_pair)):
            decision["reason"]="endpoints lack aligned prose roles or source coordinates"
            continue
        if left["box"][1] < .60 * before["height"] or right["box"][3] > .35 * after["height"]:
            decision["reason"]="endpoints outside page-turn bands"
            continue
        left_column, right_column = left.get("column"), right.get("column")
        if (left_column and left_column["index"]!=left_column["count"]) or (
                right_column and right_column["index"]!=1) or any("spans only part" in p["order_method"] for p in (before,after)):
            decision["reason"]="endpoints are not the boundary columns of reading order"
            continue
        tail, head = left["text"].rstrip(), right["text"].lstrip()
        if not re.search(r"[^\W\d_][\-‐\u00ad]$", tail) or not re.match(r"[^\W\d_]", head) or not head[0].islower():
            decision["reason"]="no literal letter-hyphen and lowercase letter at the join"
            continue
        anchors = [anchor(left,before),anchor(right,after)]
        ocr = [item for item in anchors if item["source"]=="ocr"]
        reasons = ["adjacent physical pages","body roles and reading-order edges","page-end hyphen and lowercase continuation"]
        if any(line["role"]=="heading_candidate" for line in (left,right)):
            reasons.append("size-only heading candidate aligned with two neighboring body lines")
        tier = "native"
        if ocr:
            if any(len(re.findall(r"[^\W\d_]+",line["text"]))<minimum
                   for line,minimum in ((left,2),(right,3))):
                decision["reason"]="insufficient OCR prose context"
                continue
            left_y = sum(left["box"][1::2])/(2*before["height"])
            right_y = sum(right["box"][1::2])/(2*after["height"])
            x_shift = abs(left["box"][0]/before["width"]-right["box"][0]/after["width"])
            if not .66<=left_y<=.91 or not .095<=right_y<=.30:
                decision["reason"]="OCR endpoints outside the restricted body bands"
                continue
            if ((not left_column and not right_column and x_shift>.09) or
                    any("review" in p["order_method"] or any(not e["accepted"] for e in p.get("reading_order_evidence",[]))
                        for p in (before,after))):
                decision["reason"]="OCR page edges are not aligned or layout needs review"
                continue
            lexical = ocr_word_reason(tail,head)
            if not lexical:
                decision["reason"]="OCR join lacks recognizable word fragments"
                continue
            reasons.append(lexical)
            known = [item["confidence"] for item in ocr if item["confidence"] is not None]
            tier = ("ocr_low_confidence" if known and min(known)<75 else
                    "ocr_only" if len(ocr)==2 else "mixed_ocr")
        decision.update(status="candidate",tier=tier,
                        body_y=[left["box"][1]/before["height"],right["box"][3]/after["height"]],
                        columns=[left_column,right_column],
                        ocr_confidence=[item.get("confidence") for item in anchors])
        joins.append({"anchors":anchors,"prefix":tail[:-1],"hyphen":tail[-1],"suffix":head,
                      "spellings":{"with_hyphen":tail+head,"without_hyphen":tail[:-1]+head},
                      "tier":tier,"needs_visual_review":bool(ocr),"basis":reasons})
    return joins


def passage_matches(pages, joins, phrase, limit):
    needle = normalized(phrase)
    if not needle:
        raise ValueError("search phrase is empty after normalization")
    matches = []
    for page in pages:
        for line in page["lines"]:
            if len(matches) >= limit:
                return matches
            if any(needle in normalized(value) for value in
                   (line["text"], line.get("display_text", line["text"]))):
                matches.append({"form": "line", "anchors": [anchor(line, page)]})
        by_id = {line["id"]: line for line in page["lines"]}
        for block in page.get("blocks", []):
            if len(matches) >= limit:
                return matches
            if len(block["line_ids"]) < 2:
                continue
            display = block["display_text"]
            text = normalized(display)
            def offset(point):
                prefix = display[:point]
                return len(normalized(prefix)) + int(bool(prefix) and prefix[-1].isspace())

            members = [(offset(m["start"]),offset(m["end"]),m)
                       for m in block["members"]]
            for match in re.finditer(r"(?="+re.escape(needle)+")", text):
                start,end = match.start(),match.start()+len(needle)
                selected = [m for a,b,m in members if a<end and b>start]
                if len(selected)>1:
                    matches.append({"form":"adjacent_block_lines","block_id":block["id"],
                                    "members":selected,
                                    "anchors":[anchor(by_id[m["line_id"]],page) for m in selected]})
                    if len(matches)>=limit:
                        return matches
    for join in joins:
        if len(matches) >= limit:
            break
        forms = []
        for label, hyphen in (("with_hyphen", join["hyphen"]), ("without_hyphen", "")):
            left = normalized(join["prefix"] + hyphen)
            text = normalized(join["prefix"] + hyphen + join["suffix"])
            if crosses(text, len(left), needle):
                forms.append(label)
        if forms:
            matches.append({"form": "cross_page_candidate", "spellings_matched": forms,
                            "anchors":join["anchors"],"spellings":join["spellings"],"tier":join["tier"],
                            "needs_visual_review":join["needs_visual_review"],"basis":join["basis"]})
    return matches


def crosses(text, boundary, needle):
    return any(
        match.start() < boundary and match.start() + len(needle) >
        boundary + (text[boundary:boundary+1] == " ")
        for match in re.finditer(r"(?=" + re.escape(needle) + ")", text))


def margin_roles(pages):
    seen = defaultdict(set)
    candidates = {}
    numbers = re.compile(r"(?:page\s+|p\.\s*)?([0-9]{1,5}|[ivxlcdm]{1,8})(?:\s+of\s+\d+)?", re.I)
    for page in pages:
        for line in page["lines"]:
            if not line["box"] or not page["height"]:
                continue
            y = sum(line["box"][1::2])/(2*page["height"])
            if y < .095 or y > .91:
                side = "running_header" if y<.095 else "running_footer"
                signature = re.sub(r"\d+","#",normalized(line["text"]))
                candidates[line["id"]] = side,signature
                seen[side,signature].add(page["page"])
    for page in pages:
        found = []
        for line in page["lines"]:
            key = candidates.get(line["id"])
            if not key or line["role"] not in {"text","heading_candidate"}:
                continue
            number = numbers.fullmatch(line["text"].strip())
            if number:
                text = number[1].casefold()
                if text.isdecimal():
                    text = str(int(text))
                found.append(dict(anchor(line,page),printed=text))
                line["role"] = "page_number"
            elif len(seen[key])>=2:
                line["role"] = key[0]
        unique = {item["printed"] for item in found}
        confirmed = len(unique)==1
        page["folio"] = dict(physical=page["page"],pdf_label=page.get("label") or None,
                             printed=found[0]["printed"] if confirmed else None,
                             printed_candidate=found[0] if confirmed else None,candidates=found,
                             status="confirmed" if confirmed else "ambiguous" if unique else "unmarked")


def table_profile(table):
    rows = defaultdict(list)
    for cell in table["cells"]:
        if cell["row"]>0 and cell.get("state")!="rule_artifact":
            rows[cell["row"]].append(cell)
    return [sorted(group,key=lambda cell:cell["col"]) for _,group in sorted(rows.items())]


def numeric_cell(cell):
    return measurement(cell["text"])["kind"] not in {"blank","missing","not_applicable","unparsed"}


def compare_column_geometry(before, after, a, b):
    first = [x/before["width"] for x in a]
    second = [x/after["width"] for x in b]
    shifts = [y-x for x,y in zip(first,second)]
    translation = median(shifts)
    residuals = [abs(x-translation) for x in shifts]
    widths_a = [y-x for x,y in zip(first,first[1:])]
    widths_b = [y-x for x,y in zip(second,second[1:])]
    interval_changes = [abs(y-x) for x,y in zip(widths_a,widths_b)]
    geometry = {"page_widths":[before["width"],after["width"]],"prior_boundaries":a,
                "following_boundaries":b,"normalized_translation":translation,
                "normalized_residuals":residuals,"normalized_interval_changes":interval_changes,
                "limits":{"translation":.019,"residual":.009,"interval_change":.013}}
    if max(residuals)>.009 or max(interval_changes)>.013:
        return geometry,"column boundaries moved: shape changed"
    if abs(translation)>.019:
        return geometry,"column boundaries moved: excessive whole-table translation"
    return geometry,None


def caption_subject(table):
    text = table.get("caption","")
    reference = OBJECT_REF.match(text)
    if reference:
        text = text[reference.end():]
    return normalized(re.sub(r"[^\w\s]", " ", CONTINUED.sub("",text))).strip()


def continuation(before, after, previous, following, inherited_headers):
    rows_a, rows_b = table_profile(previous), table_profile(following)
    a,b = previous.get("column_bounds",[]), following.get("column_bounds",[])
    if not rows_a or not rows_b or len(a)<2 or len(a)!=len(b) or previous["method"]!=following["method"]:
        return None, "incompatible table geometries"
    differences = [round(abs(x-y),2) for x,y in zip(a,b)]
    geo,error = compare_column_geometry(before,after,a,b)
    if error:
        return None, {"reason":error,"distances":differences,"geometry":geo}
    topics = [caption_subject(table) for table in (previous,following)]
    if all(topics) and topics[0]!=topics[1]:
        return None, {"reason":"caption subjects differ","subjects":topics,"geometry":geo}
    header = inherited_headers or header_cells(previous)
    if not header:
        return None, "previous table has no supported column headers"
    def signature(row):
        return [(c["col"],c["colspan"],normalized(c["text"])) for c in row if c.get("box")]

    repeated = signature(header)==signature(rows_b[0])
    data = rows_b[1:] if repeated else rows_b
    if not repeated:
        if header_cells(following):
            return None, "different column headings"
        if previous["method"]!="ruled_grid" and not all(
                table.get("alignment_verified") for table in (previous,following)):
            return None, "alignment grid needs visual verification"
    head_ids = {h["id"] for h in header}
    numeric = {c["col"] for row in rows_a for c in row
               if c["id"] not in head_ids and numeric_cell(c)}
    if (not repeated and not numeric) or any(not numeric.issubset(
            {c["col"] for c in row if numeric_cell(c) or measurement(c["text"])["kind"] in {"blank","missing","not_applicable"}}
            ) for row in data):
        return None,"numeric column profile changed"
    if not data:
        return None, "no continuation data"
    header_units = {h["col"]:match[1] for h in header if (match:=UNIT.search(h["text"]))}
    unit_errors = [{"id":c["id"],"expected":header_units[c["col"]],"found":unit}
                   for row in data for c in row
                   if c["col"] in header_units and (unit:=measurement(c["text"]).get("unit"))
                   and unit!=header_units[c["col"]]]
    if unit_errors:
        return None,{"reason":"explicit units disagree with predecessor columns",
                     "cells":unit_errors,"geometry":geo}
    return ({"previous":previous["id"],"continued_by":following["id"],"pages":[before["page"],after["page"]],
             "number":previous["number"],"boundary_distances":differences,"geometry":geo,
             "basis":["adjacent physical pages","matching table number and continuation marker",
                      "compatible normalized column structure","compatible data or repeated headings"],
             "header_mode":"repeated" if repeated else "retained_from_previous_page",
             "header_ids":[c["id"] for c in header],
             "rows":[{"physical_page":after["page"],"cell_ids":[c["id"] for c in row]} for row in data],
             "column_headers":{c["id"]:[h["id"] for h in header if h["col"]<=c["col"]<h["col"]+h["colspan"]]
                               for row in data for c in row}},header), None


def continued_tables(pages):
    links, rejected, headers = [], [], {}
    for before, after in zip([None]+pages,pages):
        for table in after["tables"]:
            number = table.get("number")
            previous = [item for item in before["tables"] if item.get("number")==number] if before and number else []
            if not table.get("continuation_marker"):
                if previous:
                    rejected.append({"id":table["id"],"reason":"no explicit continuation marker"})
                continue
            if not before or after["page"] != before["page"]+1:
                error = "previous physical page was not extracted"
            elif len(previous)!=1 or sum(t.get("number")==number for t in after["tables"])!=1:
                error = "table number missing or ambiguous on adjacent pages"
            else:
                parent = previous[0]
                link,error = continuation(before,after,parent,table,headers.get(parent["id"]))
                if link:
                    record,headers[table["id"]] = link
                    if record["header_mode"]=="repeated":
                        for cell in table_profile(table)[0]:
                            cell["header_candidate"] = True
                    links.append(record)
            if error:
                rejected.append({"id":table["id"],"reason":error})
    return links,rejected

def heading(line, page):
    text = line["text"].strip()
    number = re.match(r"^(\d+(?:\.\d+)*)[.]?\s+\S", text)
    label = line.get("section_number") or (number[1] if number else None)
    result = {**anchor(line,page),"role":line["role"],"number":label,
              "level_candidate":1+label.count(".") if label else None,
              "basis":"explicit number" if label else "text role"}
    if line.get("number_source"):
        result.update(number_source=line["number_source"],section_box=line["section_box"])
    return result


def object_index(pages, continuations):
    groups = {}
    scope = "body"
    appendix = re.compile(r"^\s*(?:appendix\s+([A-Z0-9]+)(?:[:.]\s*|\s*$|\s+)|附录\s*([A-Z0-9一二三四五六七八九十]+))",re.I)
    linked = {link["continued_by"]:link["previous"] for link in continuations}
    for page in pages:
        table_refs = {table.get("caption_id"):table for table in page["tables"]}
        for line in page["lines"]:
            start=appendix.match(line["text"])
            if start and (line.get("bold") or line["role"] in {"heading","heading_candidate"}
                          or start.end()==len(line["text"])):
                scope="appendix "+(start[1] or start[2]).upper()
            for match in OBJECT_REF.finditer(line["text"]):
                kind,number = object_parts(match)
                group = groups.setdefault((kind,number,scope),
                                          dict(kind=kind,number=number,scope=scope,captions=[],mentions=[]))
                item = anchor(line,page)
                if line["role"]==kind+"_caption" and line.get("number")==number and not line["text"][:match.start()].strip():
                    table = table_refs.get(line["id"])
                    regions = [{"id":table["id"],"box":table["box"]}] if table else line.get("figure_regions",[])
                    images = {image["id"]:image["box"] for image in page["images"]}
                    regions = [dict(r,box=r.get("box",images.get(r["id"])),physical_page=page["page"])
                               for r in regions]
                    group["captions"].append(dict(item,regions=regions,
                                                  continued_from=linked.get(table["id"]) if table else None))
                elif line["role"] not in {"running_header","running_footer","table_text","page_number"}:
                    group["mentions"].append(item)
    for group in groups.values():
        group["first_mention"] = group["mentions"][0] if group["mentions"] else None
        group["status"] = ("ambiguous_caption" if sum(not item["continued_from"] for item in group["captions"])>1
                           else "located" if group["captions"] else "no_caption")
    return list(groups.values())


def object_lookup(phrase,layout,limit):
    query=OBJECT_REF.fullmatch(phrase.strip().rstrip("."))
    if not query:
        return None
    kind,number=object_parts(query)
    groups=[]
    for item in layout.get("figure_table_index",[]):
        if item["kind"]!=kind or item["number"]!=number:
            continue
        groups.append({"form":"object_reference","kind":kind,"number":number,"scope":item.get("scope","body"),
                       "anchors":(item["captions"]+item["mentions"])[:max(2,limit)],"status":item["status"],
                       "first_mention":item["first_mention"]})
    return groups[:limit] or None


def evidence_records(file, page):
    types = [(page,"page"),*((line,line["role"]) for line in page["lines"])]
    for field,role in (("blocks","block"),("equations","formula"),("images","region")):
        types.extend((record,role) for record in page.get(field,[]))
    for table in page["tables"]:
        types.append((table,"table"))
        types.extend((cell,"cell") for cell in all_cells(table))
    for record,role in types:
        raw = record.get("text",record.get("raw",record.get("caption")))
        yield {"id":record["id"],"file":file,"physical_page":page["page"],"role":role,
               "text":raw,"display_text":record.get("display_text",raw),"box":record.get("box"),
               "crop_box":record.get("crop_box"),
               "source":record.get("source", record.get("method", page["coordinate_system"])),
               "review":bool(record.get("review") or record.get("source")=="ocr")}


def document_views(doc, out):
    pages = [read(out / item["file"]) for item in doc["pages"]]
    margin_roles(pages)
    for page in pages:
        if page["coordinate_system"]!="page only":
            page["lines"],page["order_method"],page["reading_order_evidence"] = ordered_lines(page["lines"],page["tables"],page["width"])
        structure_page(page)
    turn_review=[]
    turns=page_turns(pages,turn_review)
    continuations, rejects = continued_tables(pages)
    inherited = {cell_id: headers for link in continuations
                 for cell_id, headers in link["column_headers"].items()}
    for page in pages:
        for table in page["tables"]:
            for cell in table["cells"]:
                if cell["id"] in inherited:
                    cell["column_headers"] = inherited[cell["id"]]
    enrich(pages,doc["path"])
    streams, headings, paragraphs, objects = [], [], [], []
    narrative = [f'\n## {doc["path"]}\n']
    for item, page in zip(doc["pages"], pages):
        by_id = {line["id"]: line for line in page["lines"]}
        streams.append(f'\n## {doc["path"]} · PDF p. {page["page"]}\n')
        narrative.append(f'\n### PDF p. {page["page"]}\n')
        for line in page["lines"]:
            if line["role"] in {"heading", "heading_candidate"}:
                headings.append(heading(line, page))
            if line["role"] in {"table_caption", "figure_caption", "footnote_candidate"}:
                objects.append({**anchor(line, page), "role": line["role"], "number": line.get("number")})
            streams.append(f'[{line["id"]} | {line["role"]}] {line.get("display_text", line["text"])}')
        for block in page.get("blocks", []):
            block_lines = [by_id[key] for key in block["line_ids"]]
            if all(line["role"] in {"text", "heading", "heading_candidate"} for line in block_lines):
                paragraphs.append({"physical_page": page["page"], **block})
            if not all(line["role"] in {"running_header", "running_footer", "page_number", "table_text"}
                       for line in block_lines):
                narrative.append(block["display_text"])
                narrative.append(f'\n[{block["id"]}]\n')
        for table in page["tables"]:
            narrative.append(f'[{table["id"]}] {table.get("caption", "Table")} → page evidence\n')
        item["folio"] = page["folio"]
        write(out / item["file"], page)
    folder = Path("evidence") / doc["id"]
    reading = folder / "reading.md"
    layout = folder / "layout.json"
    output = "\n".join(streams) + "\n"
    (out / reading).parent.mkdir(parents=True, exist_ok=True)
    (out / reading).write_text(output, encoding="utf-8")
    ledger = folder/"evidence.jsonl"
    tables = folder/"tables.tsv"
    with (out/ledger).open("w",encoding="utf-8") as stream:
        for page in pages:
            for record in evidence_records(doc["path"],page):
                stream.write(json.dumps(record,ensure_ascii=False,allow_nan=False)+"\n")
    write_tsv(out/tables,pages)
    doc.update(reading=reading.as_posix(), layout=layout.as_posix(), headings=headings,
               evidence=ledger.as_posix(),tables_tsv=tables.as_posix(),table_continuations=continuations)
    write(out / layout, {"source": doc["path"], "sha256": doc["sha256"], "pages": doc["pages"],
                         "headings": headings, "body_paragraphs": paragraphs, "objects": objects,
                         "bookmarks": doc.get("bookmarks", []), "cross_page_words": turns,"cross_page_review":turn_review,
                         "figure_table_index": object_index(pages,continuations),
                         "tables":[{**table,"physical_page":page["page"]} for page in pages for table in page["tables"]],
                         "formulas":[{**eq,"physical_page":page["page"]} for page in pages for eq in page["equations"]],
                         "page_numbers":[page["folio"] for page in pages],
                         "table_continuations": continuations,"continuation_review": rejects,
                         "evidence":ledger.as_posix(),"tables_tsv":tables.as_posix()})
    return "\n".join(narrative) + "\n"
