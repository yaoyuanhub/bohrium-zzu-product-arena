"""Direct, bounded navigation from published source IDs to actual document blocks."""
from base64 import b64encode
from collections import defaultdict
from pathlib import Path
import re
from xml.sax.saxutils import escape

from case_output import atomic_text
from note_audit import make_views
from reading_index import INTERNAL_BLOCK_FIELDS, sha256
from review_evidence import prepare
from source_index import norm, read_json


def document_for(index, doc_id):
    document = next((d for d in index["documents"] if d["id"] == doc_id), None)
    if not document or not document.get("sha256") or sha256(Path(document["path"])) != document["sha256"]:
        raise ValueError("original document is missing or changed; rebuild the index and use the new anchor ID")
    return document


def near(index, center, count):
    blocks = index["blocks"]
    def same(block):
        page = block.get("pdf_page")
        center_page = center.get("pdf_page")
        return (block["doc"] == center["doc"] and block["section_id"] == center["section_id"]
                and not (block.get("repeated_margin") or block.get("page_footer"))
                and (page is None or abs(page - center_page) <= 1))
    offset = next(i for i, b in enumerate(blocks) if center["id"] == b["id"])
    left = [b for b in blocks[:offset] if same(b)][-count:] if count else []
    right = [b for b in blocks[offset + 1:] if same(b)][:count]
    return [{"id": b["id"], "text": b["text"][:800], "pdf_page": b.get("pdf_page"),
             "printed_page": b.get("printed_page"), "section_id": b["section_id"]}
            for b in [*left, *right]]


def lookup(index, work, key, context, revision=None, draft=False):
    if revision and revision != index["signature"]:
        raise ValueError("anchor belongs to another index revision; use outline/locate after reindexing")
    blocks = {b["id"]: b for b in index["blocks"]}
    payload = {"reference": key, "index_signature": index["signature"]}
    section = next((s for s in index["sections"] if s["id"] == key), None)
    if section or any(doc["id"] == key for doc in index["documents"]):
        doc = document_for(index, section["doc"] if section else key)
        payload["document"] = document_identity(doc)
        if section:
            payload["section"] = section
        else:
            payload["sections"] = [s for s in index["sections"] if s["doc"] == key]
        selected = [b for b in index["blocks"] if b["doc"] == doc["id"] and
                    (not section or b["section_id"] == key)]
        payload["block_ids"] = [b["id"] for b in selected[:max(1, context)]]
        payload["block_count"] = len(selected)
        return payload
    if key in blocks:
        block = blocks[key]
    elif re.fullmatch(r"E\d+", key):
        catalog = work / "evidence-catalog.json"
        if catalog.is_file() and not draft:
            published = read_json(catalog)
            if published["index_signature"] != index["signature"]:
                raise ValueError("published evidence catalog is stale; use the original index or rebuild and republish")
            sources = published["sources"]
            payload.update(ledger_sha256=published["ledger_sha256"], edition=published["stage"])
        else:
            ledger_file = work / "ledger.json"
            if not ledger_file.is_file():
                raise ValueError("evidence ID requires its edition or ledger.json; locate by block ID")
            ledger = read_json(ledger_file)
            if ledger.get("index_signature") != index["signature"]:
                raise ValueError("ledger evidence IDs are stale; revalidate its anchors against the current index")
            verified, _, errors, _ = prepare(index, ledger)
            if errors:
                raise ValueError("ledger evidence unresolved: " + " | ".join(errors))
            sources = make_views(index, verified)["sources"]
            payload.update(ledger_sha256=sha256(ledger_file), edition="draft")
        matches = [s for s in sources if s["id"] == key]
        if len(matches) != 1:
            raise ValueError("evidence ID absent from this ledger revision; inspect audit or locate the term")
        evidence = matches[0]
        payload["evidence"] = evidence
        block = blocks.get(evidence.get("block"))
        if not block:
            doc_id = evidence.get("document_id")
            if not doc_id:
                matches = [d["id"] for d in index["documents"] if
                           d["file"] == evidence["file"] and d.get("sha256") == evidence.get("sha256")]
                if len(matches) != 1:
                    raise ValueError("ambiguous evidence document; rebind visual evidence to a document ID")
                doc_id = matches[0]
            doc = document_for(index, doc_id)
            page = evidence.get("pdf_page") or next(iter(re.findall(r"(?:PDF\s*(?:物理(?:第|页)?|p\.?)\s*|physical page\s*)(\d+)", evidence["locator"], re.I)), None)
            payload.update(document=document_identity(doc),
                           physical_page=int(page) if page else None, location=evidence["locator"])
            return payload
    else:
        parent = key.split(".R", 1)[0]
        block = blocks.get(parent)
        cell = next((item for item in (block or {}).get("semantic_cells", []) if item.get("id") == key), None)
        if not cell:
            raise ValueError("anchor ID is missing or stale; run locate or export-reading in the current index")
        payload["cell"] = cell
    doc = document_for(index, block["doc"])
    omitted = INTERNAL_BLOCK_FIELDS
    payload.update(block={k: v for k, v in block.items() if k not in omitted},
                   document=document_identity(doc),
                   context=near(index, block, context))
    if block.get("semantic_cells") and "cell" not in payload:
        payload["cell_ids"] = [cell["id"] for cell in block["semantic_cells"]]
    return payload


def document_identity(doc):
    return {"id": doc["id"], "file": doc.get("original_file", doc["file"]),
            "sha256": doc.get("original_sha256", doc["sha256"])}


def export(index, work, target, section_ids, after, limit):
    target = target.resolve()
    if target.suffix.lower() != ".md" or work.resolve() not in target.parents:
        raise ValueError("choose a Markdown destination inside the work directory")
    if target in {Path(d["path"]).resolve() for d in index["documents"]}:
        raise ValueError("reading export would overwrite an original source")
    sections = {s["id"]: s for s in index["sections"]}
    selected = set(section_ids)
    if selected - sections.keys():
        raise ValueError("unknown section: " + ", ".join(sorted(selected - sections.keys())))
    if selected:
        for sec in sections.values():
            if sec["parent"] in selected:
                selected.add(sec["id"])
    blocks = [b for b in index["blocks"] if (not selected or b["section_id"] in selected)
              and not (b.get("repeated_margin") or b.get("page_footer"))]
    if after:
        offset = next((i for i, b in enumerate(blocks) if b["id"] == after), None)
        if offset is None:
            raise ValueError("resume ID is absent from this export selection")
        blocks = blocks[offset + 1:]
    page = blocks[:limit] if limit else blocks
    for doc_id in dict.fromkeys(b["doc"] for b in page):
        document_for(index, doc_id)
    lines = ["# 原文阅读导出", "", "索引 " + index["signature"], ""]
    current = None
    for block in page:
        key = block["section_id"]
        if key != current:
            current = key
            lines.append("## " + sections[key]["title"] + " · " + key)
        meta = [block["id"], "段 " + str(block["paragraph"])]
        if block.get("native_id"):
            meta.append("#" + block["native_id"])
        if "pdf_page" in block:
            meta.append("PDF 物理页 " + str(block["pdf_page"]))
        if block.get("printed_page"):
            meta.append("印刷页 " + block["printed_page"])
        if block.get("source_layer") == "ocr":
            meta.append("OCR，回看原图")
        lines.extend(["", "[" + " · ".join(meta) + "]", "", block["text"], ""])
    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_text(target, "\n".join(lines) + "\n")
    return {"path": str(target), "block_count": len(page), "first": page[0]["id"] if page else None,
            "last": page[-1]["id"] if page else None, "next": page[-1]["id"] if page and len(page) < len(blocks) else None}


SHORT_FORM = re.compile(r"\(([A-Z][A-Z0-9-]{1,11})\)")


def expansion(prefix, acronym):
    letters = [letter.lower() for letter in acronym if letter.isalnum()]
    words = list(re.finditer(r"[A-Za-z][A-Za-z0-9'-]*", prefix))
    if len(words) < 2:
        return None
    start = words[max(0, len(words) - min(14, len(letters) + 5))].start()
    at = len(prefix) - 1
    for i, letter in enumerate(reversed(letters)):
        initial = i == len(letters) - 1
        while at >= start and (prefix[at].lower() != letter or
                               (initial and at > 0 and prefix[at - 1].isalnum())):
            at -= 1
        if at < start:
            return None
        at -= 1
    result = prefix[at + 1:].strip()
    if len(result.split()) < 2 or any(x in result for x in ".!?;:()"):
        return None
    return result


def terms(index, limit):
    by_term = defaultdict(dict)
    for block in index["blocks"]:
        if block.get("page_footer") or block.get("repeated_margin"):
            continue
        for match in SHORT_FORM.finditer(block["text"]):
            prefix = block["text"][max(0, match.start() - 170):match.start()].rstrip()
            term = expansion(prefix, match[1])
            if not term:
                continue
            entry = by_term[match[1]].setdefault(norm(term).casefold(), {
                "abbreviation": match[1], "full_form": term, "status": "candidate", "contexts": []})
            anchor = {"block": block["id"], "section_id": block["section_id"], "document": block["doc"],
                      "quote": term + block["text"][match.start() - (len(block["text"][:match.start()]) -
                               len(block["text"][:match.start()].rstrip())):match.end()]}
            if anchor not in entry["contexts"]:
                entry["contexts"].append(anchor)
    entries = [entry for acronym, variants in by_term.items() for entry in variants.values()]
    entries.sort(key=lambda entry: (-len(by_term[entry["abbreviation"]]), -len(entry["contexts"]), entry["abbreviation"]))
    return {"candidates": entries[:limit], "total": len(entries),
            "conflicts": {key: list(v.values()) for key, v in by_term.items() if len(v) > 1}}


def brief(index, inventory):
    return {"signature": index["signature"], "questions": inventory["questions"],
            "pending_requirements": inventory.get("pending_requirements", []),
            "delivery_constraints": inventory.get("delivery_constraints", []),
            "sections": [{k: s[k] for k in ("id", "title", "parent")} for s in index["sections"]],
            "documents": [{k: doc[k] for k in ("id", "file", "mode", "warnings")} for doc in index["documents"]],
            "visual_review": [{"id": b["id"], "label": b.get("label"), "page": b.get("pdf_page"),
                               "kind": b.get("kind"), "review": b.get("cells_review", False)}
                              for b in index["blocks"] if b.get("kind") in {"table", "caption"}][:24]}


def overlay(index, document, page, report):
    path = Path(report["image"])
    meta = document["pages"][page - 1]
    rect = report.get("region_pdf_points") or [0, 0, meta.get("width", 0), meta.get("height", 0)]
    x, y, right, bottom = rect
    w, h = right - x, bottom - y
    if w <= 0 or h <= 0:
        return {"status": "coordinate_review", "reason": "page geometry unavailable"}
    labels, parts = [], []
    colors = {"table": "#048561", "caption": "#a12b65", "left": "#166ad1", "right": "#aa4f04", "span": "#763eb1"}
    for b in index["blocks"]:
        if b["doc"] != document["id"] or b.get("pdf_page") != page or not b.get("bbox"):
            continue
        x0, y0, x1, y1 = b["bbox"]
        clipped = [max(x, x0), max(y, y0), min(right, x1), min(bottom, y1)]
        if clipped[2] <= clipped[0] or clipped[3] <= clipped[1]:
            continue
        color = colors.get(b.get("kind"), colors.get(b.get("column"), "#506482"))
        a, c, e, f = clipped
        label = b["id"] + (" " + b["label"] if b.get("label") else "")
        parts.append('<rect x="%g" y="%g" width="%g" height="%g" fill="none" stroke="%s" stroke-width="0.8"/>'
                     % (a-x, c-y, e-a, f-c, color))
        parts.append('<text x="%g" y="%g" fill="%s" font-size="6" font-family="sans-serif">%s</text>'
                     % (a-x+1, max(6, c-y-1), color, escape(label)))
        labels.append({"id": b["id"], "bbox_page": b["bbox"], "bbox_clipped": clipped,
                       "kind": b.get("kind"), "column": b.get("column")})
    svg = path.with_suffix(".overlay.svg")
    head = '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 %g %g">' % (w, h)
    img = '<image x="0" y="0" width="%g" height="%g" xlink:href="data:image/png;base64,%s"/>' % (
        w, h, b64encode(path.read_bytes()).decode("ascii"))
    atomic_text(svg, "\n".join([head, img, *parts, "</svg>"]) + "\n")
    return {"status": "rendered" if labels else "coordinate_review", "path": str(svg),
            "coordinate_system": "displayed PDF points, origin top-left", "rotation": meta.get("rotation"),
            "page_size": [meta.get("width"), meta.get("height")], "region": rect, "blocks": labels}
