"""Resolve evidence to exact source substrings before building reader views."""
from copy import deepcopy
import re


LIGATURES = dict(zip("ﬀﬁﬂﬃﬄ", ("ff", "fi", "fl", "ffi", "ffl")))
EQUIVALENT_GLYPHS = {"−": "-", "≤": "<=", "≥": ">=", "≠": "!="}
SOFT_BREAK = re.compile(r"(?<=[A-Za-z])-[ \t]*\r?\n[ \t]*(?=[a-z])")
CAPTION = re.compile(r"^(?:fig(?:ure)?\.?|table|图|表)\s*(\d+[a-z]?)\b", re.I)
POLARITY = (
    (r"\bincreas(?:e[sd]?|ing)\b|\brose\b|增加|升高", r"\bdecreas(?:e[sd]?|ing)\b|\bfell\b|降低|下降"),
    (r"\bno(?:t)?\s+(?:statistically )?significant\b|无显著|未显著", r"\bstatistically significant\b|具有显著性"),
)


def signals(text, positive, negative):
    return [bool(re.search(positive, re.sub(negative, "", text, flags=re.I), re.I)),
            bool(re.search(negative, text, re.I))]


def mapped(text, layout=False):
    normalized, offsets = [], []
    skip = {i for m in SOFT_BREAK.finditer(text) for i in range(m.start(), m.end())} if layout else set()
    for i, char in enumerate(text):
        if char == "\u00ad" or i in skip:
            continue
        if "！" <= char <= "～":
            char = chr(ord(char) - 0xfee0)
        if char.isspace():
            if normalized and normalized[-1] != " ":
                normalized.append(" ")
                offsets.append(i)
            continue
        replacement = LIGATURES.get(char, EQUIVALENT_GLYPHS.get(char, char))
        normalized.extend(replacement)
        offsets.extend([i] * len(replacement))
    if normalized and normalized[-1] == " ":
        normalized.pop()
        offsets.pop()
    return "".join(normalized), offsets


def excerpts(text, quote, layout=False):
    flat, offsets = mapped(text, layout=layout)
    target, _ = mapped(quote)
    if not target:
        return []
    # Literal ellipses in the material are handled as exact matches first.
    matches = list(re.finditer("(?=" + re.escape(target) + ")", flat))
    spans = [(m.start(), m.start() + len(target)) for m in matches]
    if not spans:
        parts = [p.strip() for p in re.split(r"\[\s*(?:\.{3}|…)\s*\]|\.{3}|…", target)]
        if len(parts) > 1 and all(parts):
            starts = [m.start() for m in re.finditer("(?=" + re.escape(parts[0]) + ")", flat)]
            for start in starts:
                ends = [start + len(parts[0])]
                for part in parts[1:]:
                    ends = [end + m.start() + len(part) for end in ends
                            for m in re.finditer("(?=" + re.escape(part) + ")", flat[end:end + 160 + len(part)])]
                    if len(ends) > 128:
                        return []
                spans.extend((start, end) for end in ends)
    if not spans and not layout and SOFT_BREAK.search(text):
        return excerpts(text, quote, layout=True)
    return [text[offsets[a]:offsets[b - 1] + 1] for a, b in spans]


def source_location(block):
    return {k: block[k] for k in ("doc", "section_id", "pdf_page", "printed_page", "native_id", "bbox", "label")
            if k in block}


def allowed_scope(ev, candidate):
    """Only explicit, tight original location can authorize filling an absent block."""
    doc = ev.get("doc")
    section = ev.get("section_id")
    pdf_page = ev.get("pdf_page")
    native = ev.get("native_id")
    if not (doc or section):
        return False
    if doc and candidate["doc"] != doc or section and candidate["section_id"] != section:
        return False
    if native:
        return candidate.get("native_id") == native
    if "pdf_page" in candidate:
        return pdf_page is not None and candidate["pdf_page"] == pdf_page and bool(section or ev.get("label"))
    return bool(section)


def diagnostic_matches(index, text, limit=12):
    candidates = []
    if not text:
        return candidates
    for b in index["blocks"]:
        if b.get("repeated_margin") or b.get("page_footer"):
            continue
        found = excerpts(b["text"], text)
        if found:
            candidates.append(dict(source_location(b), block=b["id"], occurrences=len(found),
                                   source_excerpt=found[0][:500], context=b["text"][:760]))
        if len(candidates) == limit:
            break
    return candidates


def prepare(index, ledger, suggestions=None, enrich=False):
    ledger = deepcopy(ledger)
    blocks = {b["id"]: (i, b) for i, b in enumerate(index["blocks"])}
    fixes, errors, review = [], [], []
    for claim in ledger["claims"]:
        for position, ev in enumerate(claim.get("evidence", [])):
            if "visual" in ev:
                continue
            received = ev.get("quote", "")
            i, block = blocks.get(ev.get("block"), (-1, None))
            matches = []
            if block:
                matches = [(block, excerpt) for excerpt in excerpts(block["text"], received)]
            elif enrich and "block" not in ev:
                matches = [(candidate, excerpt) for candidate in index["blocks"] if allowed_scope(ev, candidate)
                           for excerpt in excerpts(candidate["text"], received)]
            if block and not matches and not ev.get("cells") and not ev.get("label"):
                for other in index["blocks"][max(0, i-2):i+3]:
                    if (other["id"] != block["id"] and other["section_id"] == block["section_id"]
                            and other.get("pdf_page") == block.get("pdf_page") and not other.get("repeated_margin")):
                        matches.extend((other, excerpt) for excerpt in excerpts(other["text"], received))
            if len(matches) != 1:
                state = "ambiguous" if len(matches) > 1 else "absent or outside the safe repair scope"
                errors.append(claim["id"] + ": original excerpt " + state + " at " + str(ev.get("block")))
                if suggestions is not None:
                    suggestions.append({"claim": claim["id"], "evidence": position, "state": state,
                                        "candidate_locations": diagnostic_matches(index, received),
                                        "action": "review adjacent and wider contexts without automatic replacement"})
                continue
            match, excerpt = matches[0]
            if match["id"] != ev.get("block") or received != excerpt:
                fixes.append({"claim": claim["id"], "evidence": position, "from": ev.get("block"), "to": match["id"],
                              "submitted_quote": received, "source_quote": excerpt})
            ev.update(block=match["id"], quote=excerpt)
            for key in ("doc", "section_id", "pdf_page", "printed_page", "native_id", "bbox"):
                if key in ev and ev[key] != match.get(key):
                    errors.append(claim["id"] + ": declared " + key + " disagrees with " + match["id"])
            if enrich:
                location = {k: v for k, v in source_location(match).items() if k not in ev}
                if location:
                    ev.update(location)
                    fixes.append({"claim": claim["id"], "evidence": position, "anchor": match["id"],
                                  "location_added": location})
            if ev.get("label"):
                expected, actual = CAPTION.match(ev["label"]), CAPTION.match(match.get("label", ""))
                if (bool(expected) != bool(actual) or not match.get("label") or
                        ev["label"].casefold() != match["label"].casefold()):
                    errors.append(claim["id"] + ": caption label disagrees with " + match["id"])
            if ev.get("panel"):
                panel = re.escape(str(ev["panel"]))
                if match.get("kind") not in {"caption", "fig"} or not match.get("label"):
                    errors.append(claim["id"] + ": panel must reference an identified caption region")
                elif not re.search(r"\(\s*" + panel + r"\s*\)|\bpanel\s+" + panel + r"\b", excerpt, re.I):
                    errors.append(claim["id"] + ": panel marker absent from caption excerpt")
                else:
                    markers = set(re.findall(r"\(\s*([a-z])\s*\)|\bpanel\s+([a-z])\b", excerpt, re.I))
                    message = "multiple panels in excerpt; confirm the clause for " if len(markers) > 1 else "verify the caption clause belongs to panel "
                    review.append(claim["id"] + ": " + message + ev["panel"])
            if ev.get("cells") and match.get("label") and ev.get("label") != match["label"]:
                errors.append(claim["id"] + ": identify the indexed table label " + match["label"])
        cited = " ".join(e.get("quote", "") for e in claim.get("evidence", []))
        for positive, negative in POLARITY:
            claim_sides = signals(claim["text"], positive, negative)
            source_sides = signals(cited, positive, negative)
            if sorted(claim_sides) == sorted(source_sides) == [False, True] and claim_sides != source_sides:
                review.append(claim["id"] + ": excerpt and claim contain opposing direction or significance terms")
    return ledger, fixes, errors, list(dict.fromkeys(review))
