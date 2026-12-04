"""Track the source and target sentence of each glossary occurrence."""

import re
from collections import Counter

from common import nonempty
from links import literals


ENDING = re.compile(r'(?:[。！？!?]+|\.(?=\s|$))["”’」』）)\]]*')
ABBREVIATION = re.compile(r"(?:(?i:\b(?:figs?|eqs?|refs?|al|e\.g|i\.e|vs|dr|no|approx))|(?<!\S)[A-Z])\.$")


def sentences(text):
    masked = list(text)
    for _, _, start, stop in literals(text):
        masked[start:stop] = "x" * (stop - start)
    masked = "".join(masked)
    start = 0
    result = []
    for end in ENDING.finditer(masked):
        sentence = text[start:end.end()].strip()
        if end.group().startswith(".") and ABBREVIATION.search(masked[start:end.start() + 1]):
            continue
        if sentence:
            result.append(sentence)
        start = end.end()
    if text[start:].strip():
        result.append(text[start:].strip())
    return result


def expression(label):
    before = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", label[0]) else ""
    after = r"(?![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", label[-1]) else ""
    return before + re.escape(label) + after


def matches(text, labels, sensitive=False):
    pattern = "|".join(expression(label) for label in sorted(set(labels), key=lambda x: (-len(x), x)))
    return list(re.finditer(pattern, text, 0 if sensitive else re.I)) if pattern else []


def source_terms(term):
    return [term["source"], *term["source_aliases"]]


def applies(term, key):
    return not term["ids"] or key in term["ids"]


def relevant_terms(block, terms):
    return [term for term in terms if applies(term, block["id"]) and
            matches(block["source"], source_terms(term), term["case_sensitive"])]


def quote_span(sentence, quote):
    if not nonempty(quote):
        return None
    start = sentence.find(quote)
    if start < 0 or sentence.find(quote, start + 1) >= 0:
        return None
    return start, start + len(quote)


def audit_terms(block, text, terms, links):
    key = block["id"]
    originals, translations = sentences(block["source"]), sentences(text)
    rows, issues = [], []
    terms = relevant_terms(block, terms)
    aliases = {name: term["term_id"] for term in terms for name in [term["term_id"], *source_terms(term)]}
    keys = [(aliases.get(item["term"], item["term"]), item["source_sentence"], item["occurrence"]) for item in links]
    link_keys = Counter(keys)
    used = set()
    for term in terms:
        name = term["source"]
        term_id = term["term_id"]
        labels = [term["target"], *term.get("aliases", [])]
        sensitive = term["case_sensitive"]
        source_hits = [matches(sentence, source_terms(term), sensitive) for sentence in originals]
        counts = [len(hits) for hits in source_hits]
        found = {i: matches(sentence, labels, sensitive) for i, sentence in enumerate(translations, 1)}
        for number, sentence in enumerate(translations, 1):
            for hit in matches(sentence, term["retired_target_terms"], sensitive):
                if any(allowed.start() <= hit.start() and hit.end() <= allowed.end() and
                       allowed.span() != hit.span() for allowed in found[number]):
                    continue
                issues.append({"code": "retired_target_term", "term": name, "term_id": term_id,
                               "target_sentence": number, "target_text": sentence, "matched": hit.group(),
                               "preferred": term["target"]})
        if not any(counts):
            continue
        accepted = {}
        claimed = {}
        for link, location in zip(links, keys):
            if location[0] != term_id:
                continue
            s, n, t = (link[field] for field in ("source_sentence", "occurrence", "target_sentence"))
            used.add(location)
            span = quote_span(translations[t - 1], link["quote"]) if 1 <= t <= len(translations) else None
            covered = [(t, hit.start()) for hit in found.get(t, []) if span and
                       span[0] <= hit.start() and hit.end() <= span[1]]
            valid = (1 <= s <= len(counts) and 1 <= n <= counts[s - 1] and span and
                     link_keys[location] == 1)
            if link["kind"] == "ellipsis":
                valid = valid and not covered and any(i <= t and hits for i, hits in found.items())
            else:
                valid = valid and len(covered) == 1
                if valid:
                    claimed.setdefault(covered[0], []).append((s, n, link["kind"]))
            if valid:
                accepted[s, n] = link
            else:
                issues.append({"code": "term_link_invalid", "term": name, "term_id": term_id, "link": link})

        used_targets = set()
        for target, linked in claimed.items():
            merge = all(kind == "merge" for _, _, kind in linked)
            if (len(linked) > 1) == merge:
                used_targets.add(target)
                continue
            for s, n, _ in linked:
                issues.append({"code": "term_link_merge", "term": name, "term_id": term_id,
                               "source_sentence": s, "occurrence": n})
                accepted.pop((s, n), None)
        same_length = len(originals) == len(translations)
        for s, count in enumerate(counts, 1):
            for n in range(1, count + 1):
                evidence = accepted.get((s, n))
                t = evidence["target_sentence"] if evidence else None
                status = evidence["kind"] if evidence else "pending"
                if not evidence and same_length:
                    options = [(s, match.start()) for match in found[s]]
                    candidate = next((item for item in options if item not in used_targets), None)
                    if candidate:
                        used_targets.add(candidate)
                        t, status = s, "matched"
                rows.append({"id": key, "term": name, "term_id": term_id, "source_sentence": s,
                             "occurrence": n, "source_count": count, "source_text": originals[s - 1],
                             "source_match": source_hits[s - 1][n - 1].group(),
                             "target_sentence": t, "target_count": len(found[t]) if t else None,
                             "target_text": translations[t - 1] if t else None,
                             "status": status, "evidence": evidence})
                if status == "pending":
                    issues.append({"code": "term_missing" if same_length else "term_alignment",
                                   "term": name, "term_id": term_id, "source_sentence": s, "occurrence": n,
                                   "source_text": originals[s - 1],
                                   "candidate_target": translations[s - 1] if same_length else None,
                                   "candidate_count": len(found[s]) if same_length else None})
        for t, hits in found.items():
            extra = sum((t, hit.start()) not in used_targets for hit in hits)
            if extra:
                issues.append({"code": "term_extra", "term": name, "term_id": term_id, "target_sentence": t,
                               "target_text": translations[t - 1], "extra": extra})
    for link, location in zip(links, keys):
        if location not in used:
            issues.append({"code": "term_link_unused", "link": link})
    return rows, issues
