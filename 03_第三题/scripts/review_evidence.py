"""Resolve evidence to exact source substrings before building reader views."""
from copy import deepcopy
import re


LIGATURES = dict(zip("ﬀﬁﬂﬃﬄ", ("ff", "fi", "fl", "ffi", "ffl")))
CAPTION = re.compile(r"^(?:fig(?:ure)?\.?|table|图|表)\s*(\d+[a-z]?)\b", re.I)
POLARITY = (
    (r"\bincreas(?:e[sd]?|ing)\b|\brose\b|增加|升高", r"\bdecreas(?:e[sd]?|ing)\b|\bfell\b|降低|下降"),
    (r"\bno(?:t)?\s+(?:statistically )?significant\b|无显著|未显著", r"\bstatistically significant\b|具有显著性"),
)


def signals(text, positive, negative):
    return [bool(re.search(positive, re.sub(negative, "", text, flags=re.I), re.I)),
            bool(re.search(negative, text, re.I))]


def mapped(text):
    normalized, offsets = [], []
    for i, char in enumerate(text):
        if char == "\u00ad":
            continue
        if "！" <= char <= "～":
            char = chr(ord(char) - 0xfee0)
        if char.isspace():
            if normalized and normalized[-1] != " ":
                normalized.append(" ")
                offsets.append(i)
            continue
        replacement = LIGATURES.get(char, char)
        normalized.extend(replacement)
        offsets.extend([i] * len(replacement))
    if normalized and normalized[-1] == " ":
        normalized.pop()
        offsets.pop()
    return "".join(normalized), offsets


def excerpts(text, quote):
    flat, offsets = mapped(text)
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
    return [text[offsets[a]:offsets[b - 1] + 1] for a, b in spans]


def prepare(index, ledger):
    ledger = deepcopy(ledger)
    blocks = {b["id"]: (i, b) for i, b in enumerate(index["blocks"])}
    fixes, errors, review = [], [], []
    for claim in ledger["claims"]:
        for ev in claim.get("evidence", []):
            if "visual" in ev:
                continue
            i, block = blocks.get(ev.get("block"), (-1, None))
            if not block:
                errors.append(claim["id"] + ": unknown evidence block " + str(ev.get("block")))
                continue
            received = ev.get("quote", "")
            matches = [(block, excerpt) for excerpt in excerpts(block["text"], received)]
            if not matches and not ev.get("cells") and not ev.get("label"):
                for other in index["blocks"][max(0, i-2):i+3]:
                    if (other["id"] != block["id"] and other["section_id"] == block["section_id"]
                            and other.get("pdf_page") == block.get("pdf_page") and not other.get("repeated_margin")):
                        matches.extend((other, excerpt) for excerpt in excerpts(other["text"], received))
            if len(matches) != 1:
                errors.append(claim["id"] + ": original excerpt absent or ambiguous at " + block["id"])
                continue
            match, excerpt = matches[0]
            if match["id"] != block["id"] or received != excerpt:
                fixes.append({"claim": claim["id"], "from": block["id"], "to": match["id"],
                              "submitted_quote": received, "source_quote": excerpt})
            ev.update(block=match["id"], quote=excerpt)
            if ev.get("label"):
                expected, actual = CAPTION.match(ev["label"]), CAPTION.match(match.get("label", ""))
                if not expected or not actual or ev["label"].casefold() != match["label"].casefold():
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
