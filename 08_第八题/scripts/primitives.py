"""Shared location, citation and publication primitives adapted from v4."""
import json
import os
import re
from pathlib import Path


def load(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def norm(value):
    return " ".join(str(value).split())

def local_file(root, name):
    if not isinstance(name, str) or not name.strip() or Path(name).is_absolute():
        raise ValueError("expected a relative file path: %r" % name)
    path = (root / name).resolve()
    path.relative_to(root.resolve())
    if not path.is_file():
        raise ValueError("missing file: %s" % name)
    return path

def pointer_value(data, pointer):
    if pointer == "":
        return data
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError("invalid JSON pointer: %r" % pointer)
    for token in pointer[1:].split("/"):
        key = token.replace("~1", "/").replace("~0", "~")
        if isinstance(data, list):
            if not key.isascii() or not key.isdigit() or str(int(key)) != key:
                raise ValueError("invalid pointer array index: %s" % key)
            data = data[int(key)]
        else:
            data = data[key]
    return data

REFERENCES = re.compile(
    r"(?im)^[ \t]*(?:(?:#{1,6}[ \t]*)?(?:参考文献|references|bibliography)[ \t]*[:：]?[ \t]*$"
    r"|\\(?:begin\{thebibliography\}|printbibliography\b|bibliography\{))"
)


def manuscript_body(text):
    return REFERENCES.split(text, maxsplit=1)[0]


def uncovered_signals(draft_text, claims):
    """Flag claim-like wording in the body which has no mapped draft span."""
    body = norm(manuscript_body(draft_text))
    covered = bytearray(len(body))
    for claim in claims.values():
        span = norm(claim.get("span", ""))
        if span:
            for match in re.finditer(re.escape(span), body):
                covered[match.start():match.end()] = b"\x01" * len(span)
    signals = r"\d+(?:\.\d+)?|首次|显著|长期稳定|从未|优于|\b(?:first|significant(?:ly)?|outperform\w*|state.of.the.art)\b"
    return ["Unmapped numeric or strong claim; check: " +
            body[max(0, m.start()-14):min(len(body), m.end()+16)]
            for m in re.finditer(signals, body, re.I) if not covered[m.start()]]

def author_in_text(author, text):
    """Accept the complete name in natural or comma-inverted ordering."""
    name = norm(author).casefold()
    if name in text:
        return True
    if "," in name:
        family, given = (part.strip() for part in name.split(",", 1))
        return bool(family and given and f"{given} {family}" in text)
    parts = name.split()
    for index in range(1, len(parts)):
        given, family = " ".join(parts[:index]), " ".join(parts[index:])
        inverted = re.escape(family) + r",\s*" + re.escape(given)
        if re.search(r"(?<!\w)" + inverted + r"(?!\w)", text):
            return True
    return False


def check_metadata(sid, source, anchors, errors, review):
    aid = source.get("metadata_anchor")
    if not aid:
        if source.get("bib"):
            review.append("%s: verify bibliography against original metadata" % sid)
        return
    anchor = anchors.get(aid, {})
    if anchor.get("source") != sid:
        errors.append("%s: bibliography anchor does not belong to this source" % sid)
        return
    quote = norm(anchor.get("quote", "")).casefold()
    bib = norm(source.get("bib", "")).casefold()
    for field in ("author", "year", "title", "venue", "doi"):
        value = source.get(field)
        if value is None:
            continue
        literals = value if isinstance(value, list) else [value]
        for item in literals:
            found = author_in_text(item, quote) if field == "author" else norm(item).casefold() in quote
            present = author_in_text(item, bib) if field == "author" else norm(item).casefold() in bib
            if not found:
                errors.append("%s: %s missing from original bibliography excerpt" % (sid, field))
            elif bib and not present:
                review.append("%s: check %s rendering in the selected citation style" % (sid, field))

def citation_registry(sources, errors):
    """Use the manuscript bibliography for numbers; use registered aliases for other styles."""
    registry = {"number": {}, "key": {}, "literal": {}}
    for sid, source in sources.items():
        bib = norm(source.get("bib", ""))
        numbered = re.match(r"^\[(\d+)\]\s*", bib)
        tex_item = re.match(r"^\\bibitem(?:\[[^\]]*\])?\{([^{}]+)\}", bib)
        entries = []
        if numbered:
            entries.append(("number", numbered.group(1)))
        key = source.get("cite_key") or (tex_item.group(1) if tex_item else "")
        if key:
            entries.append(("key", key))
        forms = source.get("citation_forms", [])
        if not isinstance(forms, list) or any(not isinstance(x, str) or not x.strip() for x in forms):
            raise ValueError("%s: citation_forms requires a list of literal author-year forms" % sid)
        entries.extend(("literal", norm(form)) for form in forms)
        for style, token in entries:
            prior = registry[style].setdefault(token, sid)
            if prior != sid:
                errors.append("ambiguous citation %s: %s and %s" % (token, prior, sid))
    return registry

def citation_occurrences(text, registry):
    """Locate individual citation tokens while retaining character offsets."""
    masked = re.sub(r"\$[^$\n]+\$|\\\(.*?\\\)", lambda m: " " * len(m[0]), text)
    if registry["number"]:
        for block in re.finditer(r"[\[［]([0-9,\s，–—-]+)[\]］]", masked):
            for part in re.split("[,，]", block.group(1)):
                endpoints = re.fullmatch(r"\s*(\d+)(?:\s*[-–—]\s*(\d+))?\s*", part)
                if not endpoints:
                    continue
                start = int(endpoints[1])
                end = int(endpoints[2] or start)
                if start > end or end - start > 250:
                    yield block.start(), block.end(), "number", part.strip()
                else:
                    for number in range(start, end + 1):
                        yield block.start(), block.end(), "number", str(number)
    tex = r"\\(?:[cC]ite[pt]?|autocite|parencite|textcite)\*?(?:\[[^\]]*\]){0,2}\{([^{}]+)\}"
    for match in re.finditer(tex, masked):
        for key in match[1].split(","):
            yield match.start(), match.end(), "key", key.strip()
    for token in registry["literal"]:
        prefix = r"(?<![A-Za-z0-9])" if re.match(r"[A-Za-z0-9]", token) else ""
        suffix = r"(?![A-Za-z0-9])" if re.search(r"[A-Za-z0-9]$", token) else ""
        spelling = r"\s+".join(re.escape(word) for word in token.split())
        for match in re.finditer(prefix + spelling + suffix, masked):
            yield match.start(), match.end(), "literal", token


def citation_tokens(text, registry):
    for _, _, style, token in citation_occurrences(text, registry):
        yield style, token

def check_citations(cid, span, refs, anchors, registry, errors, review):
    supported = {anchors[aid]["source"] for aid in refs}
    for style, token in dict.fromkeys(citation_tokens(span, registry)):
        sid = registry[style].get(token)
        if not sid:
            review.append("%s: unresolved citation marker %s; check bibliography or notation" % (cid, token))
        elif sid not in supported:
            errors.append("%s: citation %s points to %s but claim evidence belongs to %s" %
                          (cid, token, sid, ", ".join(sorted(supported))))

def check_value(cid, binding, span, refs, anchors, errors):
    aid = binding["anchor"]
    shown, original = norm(binding["draft"]), norm(binding["source_text"])
    if (aid not in refs or not shown or shown not in span or not original
            or original not in norm(anchors[aid]["quote"])):
        errors.append("%s: value binding does not match draft and excerpt: %s" % (cid, shown))
        return
    if "number" in binding:
        number = str(binding["number"]).replace("−", "-")
        for phrase in (shown, original):
            tokens = re.findall(r"[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[Ee][+-]?\d+)?",
                                phrase.replace("−", "-"))
            if number not in tokens:
                errors.append("%s: paired number %s absent from labeled value: %s" % (cid, number, phrase))
                break
    group = binding.get("group")
    if group is not None:
        labels = group if isinstance(group, dict) else {"draft": group, "source": group}
        for side, phrase in (("draft", shown), ("source", original)):
            label = labels.get(side)
            if not isinstance(label, str) or not label.strip() or norm(label) not in phrase:
                errors.append("%s: value group %r absent from %s phrase: %s" % (cid, label, side, phrase))

def clean_draft(text, locations=None):
    pieces, spans = [], {}
    active = None
    cursor = 0
    removed = 0
    for mark in MARKER.finditer(text):
        piece = text[cursor:mark.start()]
        if "⟦" in piece or "⟧" in piece:
            raise ValueError("malformed claim marker")
        pieces.append(piece)
        token = mark.group(1)
        if token == "/":
            if not active or not piece.strip():
                raise ValueError("empty span or closing mark without a claim")
            spans[active] = piece
            if locations is not None:
                locations[active] = cursor - removed
            active = None
        else:
            if active or token in spans or not IDENTIFIER.fullmatch(token):
                raise ValueError("invalid, nested or repeated claim: " + token)
            active = token
        removed += mark.end() - mark.start()
        cursor = mark.end()
    tail = text[cursor:]
    if active or "⟦" in tail or "⟧" in tail:
        raise ValueError("unclosed or malformed claim marker")
    pieces.append(tail)
    return "".join(pieces), spans

def bind_slot(result, pointer, value):
    if not pointer.startswith("/") or pointer == "/":
        raise ValueError("binding needs a JSON object field pointer: " + pointer)
    fields = [s.replace("~1", "/").replace("~0", "~") for s in pointer[1:].split("/")]
    parent = result
    for field in fields[:-1]:
        parent = parent[field]
    if not isinstance(parent, dict) or fields[-1] not in parent:
        raise ValueError("declare the result slot first: " + pointer)
    parent[fields[-1]] = value

def publish(stage, out, names):
    # Keep existing files on validation failure or recoverable replacement errors.
    backups = {}
    for name in names:
        dest = out / name
        if dest.exists():
            backups[name] = dest.read_bytes()
    published = []
    try:
        for name in names:
            os.replace(stage / name, out / name)
            published.append(name)
    except OSError:
        for name in reversed(published):
            if name in backups:
                rollback = stage / name
                rollback.write_bytes(backups[name])
                os.replace(rollback, out / name)
            else:
                (out / name).unlink()
        raise

MARKER = re.compile(r"⟦([^⟦⟧]*)⟧")

IDENTIFIER = re.compile(r"[A-Za-z0-9_.-]+")
