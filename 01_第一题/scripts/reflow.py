"""Assemble document evidence without changing the source lines or table cells."""
from collections import defaultdict
from pathlib import Path
import json
import re
import unicodedata

from contract import read, write
from elements import structure_page
from pages import ordered_lines
from structure import OBJECT_REF, object_parts
from values import all_cells, enrich, header_cells, measurement, write_tsv


def compact(text):
    return " ".join(text.split())


def normalized(text):
    return compact(unicodedata.normalize("NFKC", text).translate(
        str.maketrans({"‐": "-", "\u00ad": "-"}))).casefold()


def anchor(line, page):
    return {"id": line["id"], "physical_page": page["page"],
            "box": line["box"], "text": line["text"], "source": line["source"], "method": line["source"]}


def page_turns(pages):
    """Suggest visible hyphen continuations across adjacent physical pages."""
    joins = []
    for before, after in zip(pages, pages[1:]):
        if after["page"] != before["page"] + 1:
            continue
        ends = [[line for line in page["lines"] if line["role"] not in
                 {"running_header", "running_footer", "page_number"}]
                for page in (before, after)]
        if not all(ends):
            continue
        left, right = ends[0][-1], ends[1][0]
        if any(line["role"] != "text" or not line["box"] or line.get("direction", [1, 0])[0] < .95
               or line["source"] == "ocr" for line in (left, right)):
            continue
        if left["box"][1] < .60 * before["height"] or right["box"][3] > .35 * after["height"]:
            continue
        left_column, right_column = left.get("column"), right.get("column")
        if (left_column and left_column["index"]!=left_column["count"]) or (
                right_column and right_column["index"]!=1) or any("spans only part" in p["order_method"] for p in (before,after)):
            continue
        tail, head = left["text"].rstrip(), right["text"].lstrip()
        if not re.search(r"[^\W\d_][\-‐\u00ad]$", tail) or not re.match(r"[^\W\d_]", head) or not head[0].islower():
            continue
        joins.append({"anchors": [anchor(left, before), anchor(right, after)],
                      "prefix": tail[:-1], "hyphen": tail[-1], "suffix": head})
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
                            "anchors": join["anchors"]})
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
    return measurement(cell["text"])["kind"] not in {"blank","missing","unparsed"}


def continuation(before, after, previous, following, inherited_headers):
    rows_a, rows_b = table_profile(previous), table_profile(following)
    a,b = previous.get("column_bounds",[]), following.get("column_bounds",[])
    if not rows_a or not rows_b or len(a)<2 or len(a)!=len(b) or previous["method"]!=following["method"]:
        return None, "incompatible table geometries"
    differences = [round(abs(x-y),2) for x,y in zip(a,b)]
    if abs(before["width"]-after["width"])>4 or max(differences)>4:
        return None, {"reason":"column boundaries moved","distances":differences}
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
        if not numeric or any(not numeric.issubset({c["col"] for c in row if numeric_cell(c) or
                measurement(c["text"])["kind"] in {"blank","missing"}}) for row in data):
            return None, "numeric column profile changed"
    if not data:
        return None, "no continuation data"
    return ({"previous":previous["id"],"continued_by":following["id"],"pages":[before["page"],after["page"]],
             "number":previous["number"],"boundary_distances":differences,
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
    linked = {link["continued_by"]:link["previous"] for link in continuations}
    for page in pages:
        table_refs = {table.get("caption_id"):table for table in page["tables"]}
        for line in page["lines"]:
            for match in OBJECT_REF.finditer(line["text"]):
                kind,number = object_parts(match)
                group = groups.setdefault((kind,number),dict(kind=kind,number=number,captions=[],mentions=[]))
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
               "source":record.get("source", record.get("method", page["coordinate_system"])),
               "review":bool(record.get("review") or record.get("source")=="ocr")}


def document_views(doc, out):
    pages = [read(out / item["file"]) for item in doc["pages"]]
    margin_roles(pages)
    for page in pages:
        if page["coordinate_system"]!="page only":
            page["lines"],page["order_method"] = ordered_lines(page["lines"],page["tables"],page["width"])
        structure_page(page)
    turns = page_turns(pages)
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
                         "bookmarks": doc.get("bookmarks", []), "cross_page_words": turns,
                         "figure_table_index": object_index(pages,continuations),
                         "tables":[{**table,"physical_page":page["page"]} for page in pages for table in page["tables"]],
                         "formulas":[{**eq,"physical_page":page["page"]} for page in pages for eq in page["equations"]],
                         "page_numbers":[page["folio"] for page in pages],
                         "table_continuations": continuations,"continuation_review": rejects,
                         "evidence":ledger.as_posix(),"tables_tsv":tables.as_posix()})
    return "\n".join(narrative) + "\n"
