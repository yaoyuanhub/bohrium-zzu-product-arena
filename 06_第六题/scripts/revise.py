"""Rebuild a manuscript from source-anchored decisions. Python 3.8+, offline."""
import argparse
import bisect
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys
import tempfile
import unicodedata


def normalize(text):
    return unicodedata.normalize("NFKC", text).casefold().replace("−", "-").replace("μ", "µ")


# Ordered, within each source sentence. Never sort numbers independently of the prose.
NUMBER = re.compile(r"(?<![A-Za-z\d])(?:[+\-−]?\d+(?:[.,]\d+)*|[+\-−]?[.]\d+)(?:[eE][+\-−]?\d+)?")
UNIT = re.compile(r"(?<=[\d/])\s*(?:°[CF]|[%％°℃‰]|[munpµμkMG]?m(?:ol)?|[kM]?Pa|[kMG]?Hz|[kMmunµμ]?g|[munµμ]?s|[mµμ]?L|dB|K|[munµμk]?[VAW])(?:[²³]|[⁻][¹²³])?(?![A-Za-z])")
REF = re.compile(r"\\(?:cite\w*|ref|eqref|autoref|cref|label)\*?(?:\[[^\]\n]*\])*\{[^{}]*\}|\[(?:\d+[\s,;–—\-]*)+\]")
FIGURE = re.compile(r"(?:\bfig(?:ure)?s?\.?|图|\btable[s]?|表)\s*(S?\d+[A-Za-z]?(?:\([a-z]\))?)", re.I)
MATH = re.compile(r"\$\$[\s\S]+?\$\$|(?<!\\)\$(?!\$)[^\n$]+?(?<!\\)\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\\begin\{(equation\*?|align\*?|gather\*?)\}[\s\S]*?\\end\{\1\}")
CODE = re.compile(r"(?P<fence>\x60{3,}|~{3,})[\s\S]*?(?P=fence)|\x60[^\x60\n]+\x60")
COMPARISON = re.compile(r"(?:<=|>=|!=|≤|≥|≠|≈|[<>=])\s*(?=[+\-−]?(?:\d|[.]\d))")
CLAUSE_BREAK = re.compile(r"[;；。！？]|\b(?:whereas|but|although)\b|然而|但是|而非", re.I)
# These are review prompts. Equivalence and scope are decided by the editor.
CUES = {
    "hedge": r"\b(?:may|might|could|possibly|perhaps|potentially|suggests?|suggested)\b|可能|或许|提示",
    "negation": r"\b(?:no|not|neither|without|never|cannot|unable|failed)\b|n['’]t\b|未|无|不|没有",
    "restriction": r"\b(?:only|solely|exclusively|at least|at most|up to)\b|仅|只在|至多|至少",
    "relation": r"\b(?:associat\w*|correlat\w*|related|relationship|link(?:ed)?)\b|相关|关联",
    "causation": r"\b(?:cause[ds]?|causing|led to|leads? to|causal(?:ly)?)\b|导致|引起|造成",
    "significance": r"\b(?:significan(?:t|tly|ce)|non[- ]?significant)\b|显著",
    "universal": r"\b(?:always|every|all|each)\b|所有|每一|均为",
}


def marks(text):
    data = {
        "number-order": [normalize(x.group()) for x in NUMBER.finditer(text)],
        "units": [x.group().strip().replace("μ", "µ") for x in UNIT.finditer(text)],
        "citations": [x.group() for x in REF.finditer(text)],
        "citation-clause": [(x.group(), len(CLAUSE_BREAK.findall(text, 0, x.start()))) for x in REF.finditer(text)],
        "comparators": [x.group().strip() for x in COMPARISON.finditer(text)],
        "panels": [("table" if x.group().lower().startswith(("table", "表")) else "figure",
                    normalize(x.group(1))) for x in FIGURE.finditer(text)],
        "math": [x.group() for x in MATH.finditer(text)],
        "code": [x.group() for x in CODE.finditer(text)]
    }
    for key, pattern in CUES.items():
        data[key] = [x.group() for x in re.finditer(pattern, text, re.I)]
    return data


def form_pattern(form):
    start = r"(?<![A-Za-z0-9_])" if form[0].isascii() and form[0].isalnum() else ""
    end = r"(?![A-Za-z0-9_])" if form[-1].isascii() and form[-1].isalnum() else ""
    return start + re.escape(form) + end


def contains_form(text, form):
    return re.search(form_pattern(form), text)


def comparison_terms(text, terms, row_id):
    """Place known group names in reading order, preferring the longest overlapping match."""
    spans = []
    for term in terms:
        if "scope" in term and row_id not in term["scope"]:
            continue
        for form in [term["preferred"]] + term.get("aliases", []):
            for m in re.finditer(form_pattern(form), text):
                spans.append((m.start(), -len(m.group()), term["concept"]))
    ordered = []
    consumed = 0
    for begin, negative_length, concept in sorted(spans):
        if begin >= consumed:
            ordered.append(concept)
            consumed = begin - negative_length
    return ordered


def check_terms(rows, terms):
    for term in terms:
        for key in ("concept", "preferred", "source"):
            if not isinstance(term.get(key), str) or not term[key].strip():
                raise ValueError("term needs " + key)
        aliases = term.get("aliases", [])
        if not isinstance(aliases, list) or any(not isinstance(v, str) or not v for v in aliases):
            raise ValueError("aliases must be non-empty strings")
        if "scope" in term and (not isinstance(term["scope"], list) or
                                 not set(term["scope"]) <= {r["id"] for r in rows}):
            raise ValueError("term scope references unknown row IDs")
    for idx, first in enumerate(terms):
        for second in terms[idx + 1:]:
            a, b = first.get("scope"), second.get("scope")
            overlaps = a is None or b is None or bool(set(a) & set(b))
            if overlaps and first["concept"] == second["concept"] and first["preferred"] != second["preferred"]:
                raise ValueError("conflicting preferred forms: " + first["concept"] + ". Scope the rules or retain the unresolved wording and log the conflict.")


def term_flags(before, after, row_id, terms):
    for term in terms:
        if "scope" in term and row_id not in term["scope"]:
            continue
        preferred = term["preferred"]
        aliases = [a for a in term.get("aliases", []) if a != preferred]
        # Mask correct uses so embedded aliases do not trigger inside the preferred phrase.
        masked = re.sub(form_pattern(preferred), lambda m: "_" * len(m.group()), after)
        found = [a for a in aliases if contains_form(masked, a)]
        has_source = any(contains_form(before, a) for a in [preferred] + aliases)
        if found or (has_source and not contains_form(after, preferred)):
            yield "term:" + term["concept"], found or [preferred], "expected " + preferred


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def sentence_gap(original_gap, previous, row):
    """Recover target-language word spacing only at an unambiguous translated boundary."""
    if "separator_before" in row:
        chosen = row["separator_before"]
        if chosen not in ("", " ") or previous is None or original_gap not in ("", " "):
            raise ValueError(row["id"] + ": separator_before can only change a simple in-paragraph gap")
        return chosen
    if original_gap or previous is None:
        return original_gap
    if (re.search(r"[。！？][”’」』）]*$", previous["before"])
            and re.search(r"""[.!?]["'”’)]*$""", previous["after"])
            and re.match(r"""["'“‘(]?[A-Za-z0-9]""", row["after"])):
        return " "
    return original_gap


def atomic_write(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data.encode("utf-8"))
    Path(tmp.name).replace(path)


def render(source_path, plan, out):
    raw = source_path.read_bytes()
    source_hash = hashlib.sha256(raw).hexdigest()
    source = raw.decode("utf-8-sig")
    if plan.get("sha256", source_hash) != source_hash:
        raise ValueError("source hash mismatch; re-anchor to the intended version")
    rows = plan["rows"]
    if not isinstance(rows, list) or not rows or not isinstance(plan.get("source"), str) or not plan["source"].strip():
        raise ValueError("need source locator and ordered, non-empty rows")
    ids = [row["id"] for row in rows]
    if any(not isinstance(i, str) or not i.strip() for i in ids) or len(set(ids)) != len(ids):
        raise ValueError("row IDs must be unique non-empty strings")
    terms = plan.get("terms", [])
    check_terms(rows, terms)
    line_starts = [0] + [x.end() for x in re.finditer(r"\r\n|\r|\n", source)]
    pos = 0
    chunks, changes, flags, notes = [], [], [], []
    def flag(row, key, old, new):
        disposition = row.get("reviewed", {}).get(key, "")
        flags.append(dict(id=row["id"], check=key, source=old, target=new,
                          decision=disposition, state="reviewed" if disposition.strip() else "open"))

    for row in rows:
        rid, before, after = row["id"], row["before"], row["after"]
        types = row["types"]
        if isinstance(types, list) and "pending" in types:
            raise ValueError(rid + ": sentence candidate still awaits review")
        if (not isinstance(before, str) or not before.strip() or not isinstance(after, str) or
                not isinstance(types, list) or not types or
                any(not isinstance(t, str) or not t.strip() for t in types) or not row["reason"].strip()):
            raise ValueError(rid + ": incomplete editorial decision")
        if set(types) & {"keep", "layout"} and before != after:
            raise ValueError(rid + ": keep/layout row was changed")
        if not after.strip() and "delete" not in types:
            raise ValueError(rid + ": an empty replacement needs an explicit delete decision and reason")
        index = source.find(before, pos)
        if index < 0 or source[pos:index].strip():
            raise ValueError(f"{rid}: source mismatch or missing coverage at char {pos}, next text {source[pos:pos+100]!r}")
        end = index + len(before)
        line = bisect.bisect_right(line_starts, index)
        where = {"source": plan["source"], "line": line, "column": index-line_starts[line-1]+1,
                 "start": index, "end": end, "locator": row.get("locator", "")}
        for pair in row.get("bindings", []):
            if len(pair) != 2 or any(not isinstance(v, str) or not v.strip() for v in pair) or pair[0] not in before or pair[1] not in after:
                raise ValueError(rid + ": binding excerpts must occur at both ends")
        if before != after:
            old, new = marks(before), marks(after)
            for key in old:
                differs = len(old[key]) != len(new[key]) if key in CUES else old[key] != new[key]
                if differs:
                    flag(row, key, old[key], new[key])
            if len(old["number-order"]) >= 2 and old["number-order"] == new["number-order"]:
                groups = comparison_terms(before, terms, rid)
                revised_groups = comparison_terms(after, terms, rid)
                if len(set(groups)) >= 2 and groups != revised_groups and Counter(groups) == Counter(revised_groups):
                    flag(row, "group-order", groups, revised_groups)
        if "layout" not in types:
            for key, old, new in term_flags(before, after, rid, terms):
                flag(row, key, old, new)
        old_gap = source[pos:index]
        new_gap = sentence_gap(old_gap, changes[-1] if changes else None, row)
        changes.append(dict(id=rid, location=where, before=before, after=after, types=types,
                            source_gap=old_gap, target_gap=new_gap,
                            reason=row["reason"], bindings=row.get("bindings", []), issue=row.get("issue", "")))
        notes.append(f'## {rid} · {plan["source"]} · L{line} · {row.get("locator","")}\n\n原文\n\n{before}\n\n改文\n\n{after}\n\n{"、".join(types)} — {row["reason"]}')
        if row.get("issue"):
            notes[-1] += "\n\n待确认：" + row["issue"]
        chunks.extend((new_gap, after))
        pos = end
    if source[pos:].strip():
        raise ValueError(f"uncovered text after row {ids[-1]} at char {pos}")
    chunks.append(source[pos:])
    suffix = source_path.suffix or ".txt"
    target = out / ("polished" + suffix)
    encoded = "".join(chunks)
    audit = dict(source=plan["source"], source_sha256=source_hash,
                 polished_sha256=hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
                 rows=len(rows), changed=sum(c["before"] != c["after"] for c in changes),
                 issues=[{"id":c["id"], "issue":c["issue"]} for c in changes if c["issue"]],
                 flags=flags, open=sum(f["state"] == "open" for f in flags),
                 checks=dict(Counter(f["check"] for f in flags)), terms=terms, style=plan.get("style", {}))
    out.mkdir(parents=True, exist_ok=True)
    if source_path.resolve() == target.resolve():
        raise ValueError("choose an output directory separate from the source")
    atomic_write(target, encoded)
    atomic_write(out / "changes.json", json.dumps(changes, ensure_ascii=False, indent=2))
    atomic_write(out / "review.md", "# 逐句审校\n\n" + "\n\n".join(notes) + "\n")
    atomic_write(out / "audit.json", json.dumps(audit, ensure_ascii=False, indent=2))
    return dict(rows=len(rows), changed=audit["changed"], open=audit["open"], issues=len(audit["issues"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(render(args.source, read_json(args.plan), args.output)))
    except (OSError, UnicodeError, ValueError, KeyError, TypeError, AttributeError) as error:
        sys.exit("revision error: " + str(error))


if __name__ == "__main__":
    main()
