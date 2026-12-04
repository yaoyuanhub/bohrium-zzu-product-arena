"""Bind original text or explicit visual witnesses to versioned locations."""
import math
import re

from common import stable
from quantities import equivalent, quantities, target_quantities
from tables import match_tables, materialize
from science import ClaimDiagnostic, groups, tokens, unit_context

ROLES = {"support", "context", "counter"}
VISUAL_LOC = re.compile(r"(?:pdf-page:[1-9]\d*|image:1)$")
SEPARATOR = re.compile(r"(?<=[.!?。！？])\s+(?=[A-Z0-9\u3400-\u9fff])|(?<=[。！？])(?=\S)")
ANTECEDENT = re.compile(r"^(?:it|they|this|these|those|the (?:value|result|difference))\b|^该|^其", re.I)


def occurrences(text, quote, start=0, end=None):
    return [start + hit.start() for hit in re.finditer(
        "(?=" + re.escape(quote) + ")", text[start:end]
    )]


def select_window(raw, block, low, high, name, locator):
    """Select a shortest sentence window within an already known source interval."""
    whole = block["text"]
    fragment = whole[low:high]
    boundaries = [0]
    for hit in SEPARATOR.finditer(fragment):
        if not re.search(r"\b(?:Fig|Dr|Table|et al|e\.g|i\.e)[.]$", fragment[max(0, hit.start()-12):hit.start()], re.I):
            boundaries.append(hit.end())
    boundaries.append(len(fragment))
    required = set(tokens(raw["subject"]))
    condition = set(tokens(unit_context(raw)))
    outcome = set(tokens(raw["object"])) - required
    expected_groups = groups(raw["subject"] + " " + unit_context(raw))
    quantities_needed = target_quantities(raw)
    if raw.get("measurement") or raw.get("derivation"):
        quantities_needed = []  # The explicitly referenced witnesses may be separate operands.
    options, likely = [], []
    for i in range(len(boundaries) - 1):
        for j in range(i + 1, min(i + 4, len(boundaries))):
            start, end = boundaries[i], boundaries[j]
            raw_text = fragment[start:end]
            text = raw_text.strip()
            if not text:
                continue
            start += len(raw_text) - len(raw_text.lstrip())
            end = start + len(text)
            lexical = set(tokens(text))
            amount_hits = sum(any(equivalent(source, target) for source in quantities(text))
                              for target in quantities_needed)
            joined_groups = groups(text)
            if expected_groups and joined_groups and expected_groups.isdisjoint(joined_groups):
                continue
            overlap = len(required & lexical)
            slot_score = len(condition & lexical)
            plausible = overlap >= min(2, len(required)) and (overlap or amount_hits)
            if plausible:
                likely.append((overlap + amount_hits + slot_score, start, end, text))
            if (not plausible or amount_hits != len(quantities_needed)
                    or condition and not condition <= lexical
                    or outcome and not quantities_needed and not outcome & lexical):
                continue
            if ANTECEDENT.search(text) and i > 0:
                continue
            options.append((start, end, text))
    shortest = [item for item in options if not any(
        a >= item[0] and b <= item[1] and (a, b) != item[:2] for a, b, _ in options)]
    if len(shortest) == 1:
        a, b, _ = shortest[0]
        return low + a, low + b, "Minimum contiguous sentence window matching claim terms and quantitative context."
    if not shortest:
        # When a single scoped sentence contains a contradictory value, let the numeric check diagnose it.
        single = [item for item in likely if item[1] in boundaries[:-1] or
                  not any(item[1] < candidate[1] < item[2] for candidate in likely)]
        if len(boundaries) == 2 and len(single) == 1 and quantities_needed and quantities(single[0][3]):
            _, a, b, _ = single[0]
            return low+a, low+b, "Unique same-claim sentence selected to verify the reported amount."
    candidates = [{"file": name, "locator": locator, "start": low+a, "end": low+b, "text": value[:220]}
                  for _, a, b, value in sorted(likely, key=lambda x: (-x[0], x[2]-x[1]))[:3]]
    raise ClaimDiagnostic("evidence_window_unresolved", "No unique sufficient window at the specified location.",
                          [{"file": name, "locator": locator, "start": low, "end": high}],
                          "Read the candidates and specify an exact occurrence, its context, or a more precise block.",
                          candidates=candidates, material=True)


def bind(item, documents, spans, aliases, claim=None):
    span = None
    if "span_id" in item:
        span = spans[item["span_id"]]
    name = aliases.get(item.get("file"), item.get("file"))
    if span and name and name != span["file"]:
        raise ValueError("span_id and file identify different sources")
    name = name or (span["file"] if span else None)
    doc = documents[name]
    loc = item.get("locator") or (span["locator"] if span else None)
    if "table" in item and loc is None:
        requested = list(match_tables(doc,str(item["table"]).lower()))
        if len(requested) != 1:
            raise ValueError("Table name is missing or ambiguous in this physical file")
        rows = materialize(doc,requested[0],str(item.get("row","")),item.get("column"))["rows"]
        if len(rows) != 1:
            raise ValueError("Table selector needs one unique data row")
        if item.get("column"):
            selected = rows[0]["cells"]
            if len(selected) != 1 or not selected[0] or not selected[0].get("locator"):
                raise ValueError("Table column is missing or ambiguous")
            loc = selected[0]["locator"]
            if "start" in selected[0] and item.get("quote") is None:
                item = dict(item,start=selected[0]["start"],end=selected[0]["end"])
        elif rows[0]["id"] in doc["blocks"]:
            loc = rows[0]["id"]
        else:
            raise ValueError("Use a table column for a delimited row")
    if span and loc != span["locator"]:
        raise ValueError("span_id and locator disagree")
    role = item.get("role", "support")
    if role not in ROLES:
        raise ValueError(f"Invalid evidence role {role!r}")
    record = {"file": name, "locator": loc, "source_sha256": doc["sha256"], "view": doc["view"],
              "extractor_version": doc["extractor_version"], "role": role}
    for key in ("purpose", "evidence_type"):
        if key in item:
            if not isinstance(item[key], str):
                raise ValueError(f"{key} must be a string")
            record[key] = item[key]
    if "region" in item:
        if span or loc not in doc["blocks"] or not VISUAL_LOC.fullmatch(loc or ""):
            raise ValueError("Visual evidence needs an indexed physical page or image")
        box = item["region"]
        if not (isinstance(box, list) and len(box) == 4 and
                all(type(v) in (int, float) and math.isfinite(v) and 0 <= v <= 1 for v in box) and
                box[0] < box[2] and box[1] < box[3]):
            raise ValueError("Expected a normalized [left, top, right, bottom] visual region")
        for key in ("observed", "method", "precision"):
            if not isinstance(item.get(key), str) or not item[key].strip():
                raise ValueError(f"Visual {key} is required")
            record[key] = item[key]
        record.update(region=box, panel=item.get("panel"), verification="visual_manual")
        return dict(record, id=evidence_id(record)), None

    block = doc["blocks"].get(loc)
    text = block["text"] if block else ""
    low, high = (span["start"], span["end"]) if span else (0, len(text))
    quote = item.get("quote", item.get("exact"))
    prefix, suffix = item.get("prefix", ""), item.get("suffix", "")
    if not isinstance(prefix, str) or not isinstance(suffix, str):
        raise ValueError("Quote context must be strings")
    constrained = any(key in item for key in ("start", "end"))
    locator_only = quote is None and block is not None and claim is not None and not span
    selection = None
    if locator_only:
        if constrained:
            a, b = item.get("start"), item.get("end")
            if type(a) is not int or type(b) is not int or not low <= a < b <= high:
                raise ValueError("Evidence character window lies outside the selected location")
            low, high = a, b
        if block["kind"] in {"cell", "header", "table", "table_note", "table_cell", "table_header",
                             "table_row", "ocr_line"} or role != "support" or constrained:
            quote = text[low:high]
            selection = "Explicit table coordinate, context location, or character range."
        else:
            low, high, selection = select_window(claim, block, low, high, name, loc)
            quote = text[low:high]
    elif quote is None and span:
        quote = text[low:high]
    if not isinstance(quote, str) or not quote.strip():
        raise ValueError("Need an exact quote or usable source location")
    hits = occurrences(text, quote, low, high) if block else []
    hits = [p for p in hits if text[:p].endswith(prefix) and text[p + len(quote):].startswith(suffix)]
    if constrained:
        if type(item.get("start")) is not int or type(item.get("end")) is not int:
            raise ValueError("Provide integer start and end together")
        hits = [p for p in hits if p == item["start"] and p + len(quote) == item["end"]]
    fix = None
    if len(hits) != 1:
        if hits:
            raise ValueError(f"Ambiguous exact quote at {loc}")
        if span or constrained or prefix or suffix or len(quote.strip()) < 12 or not re.search(r"[^\W\d_]", quote):
            raise ValueError(f"Exact quote does not match the supplied anchor at {loc}")
        layout = loc is not None and loc.startswith("pdf-block:")
        matches = [(where, offset) for where, block in doc["blocks"].items()
                   if where.startswith("pdf-block:") == layout and not where.startswith(("pdf-table:","pdf-ocr:"))
                   for offset in occurrences(block["text"], quote)]
        if len(matches) != 1:
            raise ValueError(f"Exact quote has {len(matches)} matches in {name}")
        new_loc, start = matches[0]
        fix = {"file": name, "from": loc, "to": new_loc, "quote": quote, "start": start,
               "reason": "one distinguishable exact match in the same source"}
        loc = new_loc
    else:
        start = hits[0]
    block = doc["blocks"][loc]
    text = block["text"]
    end = start + len(quote)
    if claim is not None and role == "support" and not selection and not constrained and not prefix and not suffix and not fix:
        needed = target_quantities(claim)
        narrow = needed and not all(any(equivalent(src,target) for src in quantities(quote)) for target in needed)
        if narrow and block["kind"] in {"paragraph","caption","list"}:
            try:
                a,b,reason = select_window(claim,block,0,len(text),name,loc)
                if a <= start < end <= b and end-start < b-a and all(
                        any(equivalent(src,target) for src in quantities(text[a:b])) for target in needed):
                    fix = {"file":name,"from":loc,"to":loc,"old":[start,end],"new":[a,b],
                           "reason":"Filled the missing quantitative context within the same paragraph."}
                    start,end,selection = a,b,reason
            except ClaimDiagnostic:
                pass
        elif len(list(SEPARATOR.finditer(quote))) and block["kind"] in {"paragraph", "page", "caption", "list"}:
            try:
                a, b, reason = select_window(claim, block, start, end, name, loc)
                if (start, end) != (a, b):
                    fix = {"file": name, "from": loc, "to": loc, "old": [start, end], "new": [a, b], "reason": reason}
                    start, end, selection = a, b, reason
            except ClaimDiagnostic:
                pass  # Preserve a valid explicit quote when automatic trimming is inconclusive.
    if selection:
        record["selection"] = selection
    record.update(locator=loc, exact=text[start:end], start=start, end=end,
                  prefix=text[max(0, start-32):start], suffix=text[end:end+32],
                  section=span["section"] if span else block["section"])
    if "first_line" in block:
        record["start_line"] = block["first_line"] + text.count("\n", 0, start)
        record["end_line"] = block["first_line"] + text.count("\n", 0, end)
    for key in ("physical_page", "printed_label", "original_id", "row", "column", "flags",
                "bbox", "block_id", "page_offset", "page_view","table_id","row_id","headers","notes","ocr"):
        if key in block:
            record[key] = block[key]
    record["view"] = block.get("view", doc["view"])
    record["extractor_version"] = block.get("extractor_version", doc["extractor_version"])
    if span:
        record["span_id"] = span["id"]
        record["sentence"] = span.get("sentence")
        record["paragraph_id"] = span.get("paragraph_id",loc)
    else:
        record["paragraph_id"] = block.get("original_id",loc)
        record["sentence"] = 1 + len(list(SEPARATOR.finditer(text[:start])))
    return dict(record, id=evidence_id(record)), fix


def evidence_id(item):
    keys = ("file", "source_sha256", "view", "locator", "start", "end", "exact", "region", "observed")
    return stable("E-", {k: item[k] for k in keys if k in item})
