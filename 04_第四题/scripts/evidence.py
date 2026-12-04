"""Bind original text or explicit visual witnesses to versioned locations."""
import math
import re

from common import stable
from materials import IMAGE

ROLES = {"support", "context", "counter"}
VISUAL_LOC = re.compile(r"(?:pdf-page:[1-9]\d*|image:1)$")


def occurrences(text, quote, start=0, end=None):
    return [start + hit.start() for hit in re.finditer(
        "(?=" + re.escape(quote) + ")", text[start:end]
    )]


def bind(item, documents, spans, aliases):
    span = None
    if "span_id" in item:
        span = spans[item["span_id"]]
    name = aliases.get(item.get("file"), item.get("file"))
    if span and name and name != span["file"]:
        raise ValueError("span_id and file identify different sources")
    name = name or (span["file"] if span else None)
    doc = documents[name]
    loc = item.get("locator") or (span["locator"] if span else None)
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
    quote = item.get("quote", item.get("exact", text[low:high] if span else None))
    if not isinstance(quote, str) or not quote.strip():
        raise ValueError("Need a nonempty exact quote or span_id")
    prefix, suffix = item.get("prefix", ""), item.get("suffix", "")
    if not isinstance(prefix, str) or not isinstance(suffix, str):
        raise ValueError("Quote context must be strings")
    constrained = any(key in item for key in ("start", "end"))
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
        matches = [(where, offset) for where, block in doc["blocks"].items()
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
    record.update(locator=loc, exact=text[start:end], start=start, end=end,
                  prefix=text[max(0, start-32):start], suffix=text[end:end+32],
                  section=span["section"] if span else block["section"])
    if "first_line" in block:
        record["start_line"] = block["first_line"] + text.count("\n", 0, start)
        record["end_line"] = block["first_line"] + text.count("\n", 0, end)
    for key in ("physical_page", "printed_label", "original_id", "row", "column", "flags"):
        if key in block:
            record[key] = block[key]
    if span:
        record["span_id"] = span["id"]
    return dict(record, id=evidence_id(record)), fix


def evidence_id(item):
    keys = ("file", "source_sha256", "view", "locator", "start", "end", "exact", "region", "observed")
    return stable("E-", {k: item[k] for k in keys if k in item})
