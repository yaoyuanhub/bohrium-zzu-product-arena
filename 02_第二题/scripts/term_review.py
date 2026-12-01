"""Locate glossary occurrences and record evidence-backed sentence alignment exceptions."""
import re
from collections import defaultdict

# Keep decimals, initials and common paper abbreviations within their sentence.
STOPS = re.compile(r"""[。！？!?]+[”’")）】]*|[.]+[”’")]*?(?=\s|$)""")
ABBREV = re.compile(r"(?:\b(?:figs?|eqs?|refs?|dr|prof|vs|al|e\.g|i\.e|approx)|\b[A-Z])\.$", re.I)


def sentences(text):
    result = []
    start = 0
    for mark in STOPS.finditer(text):
        part = text[start:mark.end()].strip()
        if mark.group().startswith(".") and ABBREV.search(part):
            continue
        if part:
            result.append(part)
        start = mark.end()
    tail = text[start:].strip()
    if tail:
        result.append(tail)
    return result


def matcher(forms, sensitive):
    patterns = []
    for form in sorted(set(forms), key=len, reverse=True):
        left = r"(?<![A-Za-z0-9_])" if form[0].isascii() and form[0].isalnum() else ""
        right = r"(?![A-Za-z0-9_])" if form[-1].isascii() and form[-1].isalnum() else ""
        patterns.append(left + r"\s+".join(re.escape(word) for word in form.split()) + right)
    return re.compile("|".join(patterns), 0 if sensitive else re.I)


def positions(lines, expression):
    return [(s, k, match.start(), match.end()) for s, line in enumerate(lines, 1)
            for k, match in enumerate(expression.finditer(line), 1)]


def term_review(source, target, glossary, links):
    src, dst = sentences(source), sentences(target)
    issues, accepted = [], []
    if not isinstance(links, list):
        return [{"check":"invalid_term_link", "reason":"term_links must be an array"}], []
    remaining = list(enumerate(links))
    for term in glossary:
        name = term["source"]
        sensitive = term.get("case_sensitive", False)
        allowed = [term["target"]] + term.get("aliases", [])
        original = positions(src, matcher([name], sensitive))
        target_pattern = matcher(allowed, sensitive)
        observed = positions(dst, target_pattern)
        locations = {(s,k) for s,k,_,_ in original}
        linked, reserved = set(), set()
        for index, link in remaining[:]:
            if not isinstance(link, dict) or link.get("term") != name:
                continue
            remaining.remove((index, link))
            s, k, d = (link.get(key) for key in ("source_sentence", "occurrence", "target_sentence"))
            quote, reason, kind = (link.get(key) for key in ("quote", "reason", "kind"))
            valid = (all(type(v) is int for v in (s,k,d)) and (s,k) in locations and
                     (s,k) not in linked and 1 <= d <= len(dst) and
                     kind in ("merge", "ellipsis", "reorder") and isinstance(reason, str) and reason.strip() and
                     isinstance(quote, str) and quote.strip() and dst[d-1].count(quote) == 1)
            if valid and kind != "ellipsis":
                offset = dst[d-1].index(quote)
                slots = [(ts,tk) for ts,tk,a,b in observed if ts==d and offset<=a and b<=offset+len(quote)]
                valid = len(slots) == 1 and (kind=="merge" or slots[0] not in reserved)
                if valid and kind=="reorder":
                    reserved.add(slots[0])
            if valid:
                linked.add((s,k))
                accepted.append({**link, "source_text":src[s-1]})
            else:
                issues.append({"check":"invalid_term_link", "index":index, "source_term":name})
        pending = [(s,k) for s,k,_,_ in original if (s,k) not in linked]
        free = [(s,k) for s,k,_,_ in observed if (s,k) not in reserved]
        if not pending:
            continue
        if len(src) != len(dst):
            # Unequal sentence counts make a positional accusation unreliable.
            # Repeated terms need explicit mapping even when block totals happen to match.
            if len(original) > 1 or len(free) < len(pending):
                issues.append({"check":"term_alignment", "source_term":name, "expected":allowed,
                               "source_occurrences":[{"sentence":s,"occurrence":k,"text":src[s-1]} for s,k in pending],
                               "target_sentences":dst, "observed_occurrences":len(free)})
            continue
        by_sentence = defaultdict(list)
        for s,k in free:
            by_sentence[s].append(k)
        for s,k in pending:
            if by_sentence[s]:
                by_sentence[s].pop()
            else:
                issues.append({"check":"term", "source_term":name, "expected":allowed, "source_sentence":s,
                               "occurrence":k, "source_text":src[s-1], "target_sentence":s,
                               "target_text":dst[s-1], "location_basis":"sentence_order_and_count"})
    issues += [{"check":"invalid_term_link", "index":index, "reason":"unknown or out-of-scope term"}
               for index,_ in remaining]
    return issues, accepted
