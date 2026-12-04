"""Compile reviewed edits and citations in the manuscript's visible reading order."""
from collections import OrderedDict
import re

from common import Problem, exact, norm
from documents import calculate, numeric_values, select
from formatting import Style
from identity import resolve
from library import DOI, doi

OPEN, CLOSE = "\ue000", "\ue001"
TOKEN = re.compile(OPEN + r"(\d+)" + CLOSE)
PROTECTED = [
    r"(?ms)^[ ]{0,3}(?:\x60{3,}|~{3,})[^\n]*\n.*?^[ ]{0,3}(?:\x60{3,}|~{3,})[ \t]*$",
    r"\x60+[^ \x60\n]?[^\x60\n]*\x60+", r"(?s)\$\$.*?\$\$|\$(?!\s)[^$\n]+\$",
    r"(?s)\\\(.*?\\\)|\\\[.*?\\\]|\\begin\{(?:equation\*?|align\*?|verbatim\*?|lstlisting)\}.*?\\end\{(?:equation\*?|align\*?|verbatim\*?|lstlisting)\}",
    r"(?s)<!--.*?-->", r"!?[\[][^]\n]+\]\([^)\n]+\)", r"(?m)^ {0,3}\[(?:\^)?[^]\n]+\]:[^\n]*",
    r"\\(?:label|ref|eqref|pageref|url|verb)\{[^{}]*\}", r"\\verb\|[^|\n]*\|", r"(?m)(?<!\\)%[^\n]*",
    r"(?:(?<!\w)[a-zA-Z]|\])\[\s*\d+(?:\s*[,\-–]\s*\d+)*\s*\]", r"(?i)\b(?:Figure|Fig\.|Table|Eq\.|Scheme)\s*\[\d+\]",
    r"\[[^]\n]+\]\[[^]\n]*\]"
]
MARKER = re.compile(r"<sup>\[(?P<super>\d+(?:\s*[,–—\-]\s*\d+)*(?::[^\]\n]+)?)\]</sup>"
                    r"|\[(?P<num>\d+(?:\s*[,–—\-]\s*\d+)*(?::[^\]\n]+)?)\]"
                    r"|\[(?P<pandoc>@[^\]\n]+)\]"
                    r"|\\(?:cite|parencite|textcite|autocite)(?:\[(?P<loc>[^\]\n]+)\])?\{(?P<tex>[^{}\n]+)\}")
HEADING = re.compile(r"(?im)^[ \t]*(?:#{1,6}[ \t]+)?(?:References|Bibliography|Works Cited|参考文献)[ \t]*$")
BIB_LINE = re.compile(r"(?m)^[ \t]*(?:\[(\d+)\]|(\d+)[.)])[ \t]*([^\n]+(?:\n(?![ \t]*(?:\[\d+\]|\d+[.)]|#|\[\^)|\s*$)[^\n]*)*)")
FOOTNOTE = re.compile(r"(?m)^[ ]{0,3}\[\^([^\]\n]+)\]:[ \t]*(.*(?:\n(?:[ ]{4}|\t).*)*)")


def overlap(pair, intervals):
    return any(pair[0] < end and pair[1] > start for start, end in intervals)


def protections(text, native=(), tex=False):
    return sorted(set([*native, *(m.span() for pattern in PROTECTED for m in re.finditer(pattern, text)
                                  if tex or not m.group().startswith("%"))]))


def markers(text, excluded):
    return (m for m in MARKER.finditer(text) if not overlap(m.span(), excluded))


def unpack(match):
    raw = match.group("num") or match.group("super")
    if raw:
        payload, _, locator = raw.partition(":")
        keys = []
        for part in payload.split(","):
            bounds = [int(x) for x in re.split(r"\s*[-–—]\s*", part.strip())]
            if len(bounds) == 1:
                keys.append(str(bounds[0]))
            elif 0 < bounds[1] - bounds[0] <= 200:
                keys.extend(str(value) for value in range(bounds[0], bounds[1]+1))
            else:
                raise Problem("Invalid or excessive citation range")
        return "number", keys, locator or None
    if match.group("tex"):
        return "key", [k.strip() for k in match.group("tex").split(",")], match.group("loc")
    fragments = match.group("pandoc").split(";")
    parsed = [re.fullmatch(r"\s*@([^,\s]+)(?:,\s*(?:p{1,2}\.\s*)?(.*))?", fragment) for fragment in fragments]
    if not all(parsed):
        raise Problem("Ambiguous Pandoc citation group")
    locators = [m.group(2) for m in parsed if m.group(2)]
    if len(locators) > 1 or len(parsed)>1 and locators:
        raise Problem("Per-item locators need an explicit citation edit")
    return "key", [m.group(1) for m in parsed], locators[0] if locators else None


def canonical(library, value):
    for key in library["items"]:
        if value == "cs-" + key.encode("utf-8").hex():
            return key
    return resolve(library, value)


def scopes(text, plan, protected=()):
    configs = plan.get("bibliographies") or {"main": plan.get("bibliography") or {}}
    if isinstance(configs, list):
        configs = {s.get("scope", s.get("id", "main")): s for s in configs}
    if not isinstance(configs, dict) or not configs:
        raise Problem("Expected bibliography scopes")
    result, extents, tables = {}, [], []
    for key, config in configs.items():
        config = config or {}
        own = config.get("old") or config.get("anchor")
        if isinstance(own, dict):
            bib_span = exact(text, own.get("exact", own.get("quote")), own)
        elif isinstance(own, str):
            bib_span = exact(text, own, config.get("location"))
        elif len(configs) == 1:
            match = next((x for x in HEADING.finditer(text) if not overlap(x.span(), protected)), None)
            if match:
                end = re.search(r"(?m)^#{1,6}\s+\S|^[ ]{0,3}\[\^[^]]+\]:", text[match.end():])
                bib_span = (match.start(), match.end()+end.start() if end else len(text))
            else:
                bib_span = (len(text), len(text))
        else:
            raise Problem(f"Scope {key} requires an exact original bibliography anchor")
        extent = config.get("body") or config.get("body_extent")
        if isinstance(extent, dict) and ("exact" in extent or "quote" in extent):
            body = exact(text, extent.get("exact", extent.get("quote")), extent)
        elif isinstance(extent, dict) and "start" in extent and "end" in extent:
            body = (extent["start"], extent["end"])
        elif isinstance(extent, list) and len(extent) == 2:
            body = tuple(extent)
        elif len(configs) == 1:
            body = (0, len(text))
        else:
            raise Problem(f"Scope {key} requires its own body extent")
        if any(type(value) is not int for value in body) or not 0 <= body[0] <= body[1] <= len(text) or overlap(body, extents) or overlap(bib_span, tables):
            raise Problem(f"Invalid or overlapping scope {key}")
        extents.append(body)
        tables.append(bib_span)
        result[key] = {"body": body, "bib": bib_span, "old": text[slice(*bib_span)],
                       "heading": config.get("heading", "References"), "include": config.get("include", "cited")}
    return result


def recover(scope, library, override):
    labels, issues, seen = {}, set(), set()
    for m in BIB_LINE.finditer(scope["old"]):
        label, content = m[1] or m[2], m[3]
        if label in seen:
            issues.add(label)
            labels.pop(label, None)
            continue
        seen.add(label)
        ids = {doi(hit.group().rstrip(".")) for hit in DOI.finditer(content)}
        candidates = {k for k, item in library["items"].items() if doi(item.get("DOI", "")) in ids}
        by_title = {k for k, item in library["items"].items()
                    if len(norm(item.get("title", ""))) >= 12 and norm(item["title"]) in norm(content)}
        if ids:
            if len(ids) != 1 or len(candidates) != 1 or by_title and not (by_title & candidates):
                issues.add(label)
                continue
        else:
            candidates = by_title
        if len(candidates) == 1:
            labels[label] = candidates.pop()
        elif len(candidates) > 1:
            issues.add(label)
    for label, key in override.items():
        key = canonical(library, key)
        if label in issues or label in labels and labels[label] != key:
            issues.add(label)
        else:
            labels[label] = key
    return labels, issues


def units(text):
    protection = protections(text)
    boundaries = re.compile(r"\n+|[。！？；;!?]+|(?<!\d)\.(?=\s|$)|(?<=\d)\.(?=\s|$)|,\s+(?=(?:while|whereas|but)\b)", re.I)
    offsets = []
    start = 0
    for match in boundaries.finditer(text):
        before = text[max(0, match.start()-18):match.end()]
        if overlap(match.span(), protection) and not match.group().startswith("\n"):
            continue
        if re.search(r"(?:\bet al|\be\.g|\bi\.e|\bFig|\bDr|\betc)\.$", before, re.I):
            continue
        end = match.start() if match.group().startswith("\n") else match.end()
        offsets.append((start, end))
        start = match.end()
    offsets.append((start, len(text)))
    entries = []
    section = ""
    for first, last in offsets:
        quote = text[first:last].strip()
        if not quote:
            continue
        first += len(text[first:last]) - len(text[first:last].lstrip())
        if quote.startswith("#"):
            section = quote.lstrip("# ").strip()
            continue
        found = [m.group() for m in markers(quote, protections(quote))]
        risk = "high" if found or re.search(r"\d|show|report|found|研究|结果|发现|表明", quote, re.I) else "review"
        entries.append({"id": f"u{first}-{first+len(quote)}", "start": first, "end": first+len(quote),
                        "line": text.count("\n", 0, first)+1, "section": section, "text": quote,
                        "markers": found, "priority": risk})
    for index, unit in enumerate(entries):
        unit["previous"] = entries[index-1]["text"] if index else ""
        unit["following"] = entries[index+1]["text"] if index+1 < len(entries) else ""
    return entries


def link_check(root, link, library, cards, bindings, final):
    key = canonical(library, link.get("record", link.get("key")))
    basis, why = link.get("basis"), link.get("why")
    picks = link.get("evidence", link.get("proofs", []))
    if basis not in {"direct", "partial", "indirect", "identity-only"} or not isinstance(why, str) or not why.strip():
        raise Problem("Each cited record needs a valid basis and a reason")
    if basis != "identity-only" and not picks:
        raise Problem("Evidence-based citation requires selected source evidence")
    proofs = []
    for pick in picks:
        if "card" in pick:
            card = cards[pick["card"]]
        else:
            original = pick.get("file", pick.get("source"))
            matched = []
            for candidate in cards.values():
                if candidate["original"] != original or "page" in pick and candidate["page"] != pick["page"]:
                    continue
                try:
                    select(root, candidate, pick)
                except Problem:
                    continue
                matched.append(candidate)
            if len(matched) != 1:
                raise Problem("Evidence file and selector must resolve to exactly one source card")
            card = matched[0]
        if bindings.get(card["original"], {}).get("key") != key:
            raise Problem(f"Proof exists but is not bound to cited version {key}")
        proofs.append(select(root, card, pick))
    calculations = [calculate(rule, proofs, final) for rule in link.get("calculations", [])]
    numeric_claims = {v for v in re.findall(r"(?<!\w)(\d+(?:\.\d+)?)\s*(?=%|percent\b|percentage points?\b|百分点)", final, re.I)}
    if basis == "direct" and numeric_claims:
        from decimal import Decimal
        observed = set()
        for proof in proofs:
            observed.update(numeric_values(proof.get("value", proof.get("quote", ""))))
        for rule in calculations:
            observed.update(numeric_values(rule["claim_text"]))
        if not {Decimal(v) for v in numeric_claims} <= observed:
            raise Problem("Selected evidence does not contain the claimed percentage")
    if basis in {"partial", "indirect"} and not link.get("limitation"):
        raise Problem("Qualified support needs an explicit limitation")
    if link.get("previous_key") and (basis == "identity-only" or not link.get("version_reason") or canonical(library, link["previous_key"]) == key):
        raise Problem("Version replacement needs new claim evidence and a version reason")
    return dict(link, record=key, proofs=proofs, calculations=calculations)


def placement_anchor(text, edit, previous):
    """Resolve repeated quotes with already inserted markers treated as zero-width."""
    cuts = []
    preceding, following = edit["preceding"], edit["following"]
    for match, _, keys, _ in previous:
        before, end = match.span()
        cut = len(text[:before].rstrip(" \t"))
        start = cut-len(preceding)
        if start >= 0 and text[start:cut] == preceding and text.startswith(following, end):
            cuts.append((start, cut, end, keys))
    searchable = text
    for _, cut, end, _ in reversed(cuts):
        searchable = searchable[:cut] + searchable[end:]
    first, last = exact(searchable, edit["old"], edit.get("location"))
    removed = 0
    for start, cut, end, keys in cuts:
        if first == start-removed:
            return first+removed, last+removed+end-cut, keys
        if cut-removed > first:
            break
        removed += end-cut
    return first+removed, last+removed, None


def compile_document(root, manuscript, plan, library, cards, bindings):
    text = manuscript.text
    if OPEN in text or CLOSE in text:
        raise Problem("Manuscript contains reserved internal delimiters")
    protected = protections(text, manuscript.protected, tex=manuscript.kind == ".tex")
    excludes = list(protected)
    notes = {}
    duplicate_notes = set()
    for match in FOOTNOTE.finditer(text):
        if overlap(match.span(), manuscript.protected):
            continue
        if match[1] in notes:
            duplicate_notes.add(match[1])
        notes[match[1]] = match
    for note in notes.values():
        excludes = [span for span in excludes if span != (note.start(), text.find("\n", note.start()) if "\n" in text[note.start():] else len(text))]
        excludes.append((note.start(), note.start(2)))
    scope_data = scopes(text, plan, protected)
    tables = [s["bib"] for s in scope_data.values()]
    for row in plan.get("noncitations", []):
        if not row.get("reason"):
            raise Problem("noncitations require reasons")
        excludes.append(exact(text, row["quote"], row.get("location", row)))
    labels = {scope: recover(spec, library, plan.get("old_labels", {}).get(scope, {})) for scope, spec in scope_data.items()}
    held, pending, events, edits, changes = set(), [], [], [], []
    pending.extend({"status": "duplicate-footnote-definition", "note": key} for key in sorted(duplicate_notes))
    raw_markers = []

    def which(start, end, requested=None):
        matches = [scope for scope, spec in scope_data.items() if spec["body"][0] <= start and end <= spec["body"][1]]
        if requested:
            if requested not in matches:
                raise Problem("Requested scope does not contain edit location")
            return requested
        return matches[0] if len(matches) == 1 else None

    def hold(scope, match, detail):
        held.add(scope)
        pending.append({"status": "numbering-scope-held", "scope": scope, "offset": match.start(), "marker": match.group(), "reason": detail})

    for match in MARKER.finditer(text):
        if overlap(match.span(), tables):
            continue
        scope = which(*match.span())
        if scope is None:
            if not overlap(match.span(), excludes):
                pending.append({"status": "citation-outside-scope", "offset": match.start(), "marker": match.group()})
            continue
        if overlap(match.span(), excludes):
            if overlap(match.span(), manuscript.protected):
                hold(scope, match, "Native complex paragraph contains a potentially linked marker")
            continue
        try:
            kind, keys, locator = unpack(match)
            old, conflict = labels[scope]
            if kind == "number":
                if any(key in conflict or key not in old for key in keys):
                    raise Problem("Original numbered entry has no unique publication identity")
                keys = [old[key] for key in keys]
            else:
                keys = [canonical(library, key) for key in keys]
            raw_markers.append((match, scope, keys, locator))
        except (ValueError, KeyError) as exc:
            hold(scope, match, str(exc))

    def event(start, end, scope, links, locator=None, original=None):
        i = len(events)
        events.append({"id": i, "start": start, "end": end, "scope": scope,
                       "keys": list(dict.fromkeys(link["record"] for link in links)), "links": links,
                       "locator": locator, "original": original})
        return OPEN + str(i) + CLOSE

    for placement in plan.get("placements", []):
        old = placement["quote"]
        links = placement.get("links") or [
            {"record": key, "basis": "identity-only", "why": placement["reason"]} for key in placement["records"]]
        body = old.rstrip()
        trimmed = body.rstrip(".。!?！？;；")
        rest = old[len(trimmed):]
        spacing = " " if trimmed and trimmed[-1].isascii() and trimmed[-1] not in " \t" else ""
        edits.append(dict(old=old, new=trimmed + spacing + "{{cite}}" + rest, reason=placement["reason"],
                          location=placement.get("location", placement), links=links,
                          scope=placement.get("scope"), placement=True, preceding=trimmed, following=rest))
    edits = [*plan.get("edits", []), *edits]
    accepted = []
    for edit in edits:
        before_event = len(events)
        try:
            old, new = edit["old"], edit["new"]
            if edit.get("placement"):
                start, end, existing_keys = placement_anchor(text, edit, raw_markers)
                if existing_keys is not None:
                    selected_keys = list(dict.fromkeys(canonical(library, link.get("record", link.get("key"))) for link in edit["links"]))
                    if existing_keys != selected_keys:
                        raise Problem("A different citation already occupies this placement")
                    continue
            else:
                start, end = exact(text, old, edit.get("location"))
            if not edit.get("reason") or OPEN in new or CLOSE in new:
                raise Problem("Edit requires a reason and plain content")
            if overlap((start, end), [*excludes, *tables]) or overlap((start, end), [(a, b) for a, b, _ in accepted]):
                raise Problem("Edit overlaps a protected range, bibliography or prior edit")
            scope = which(start, end, edit.get("scope"))
            if scope in held and ("{{cite}}" in new or MARKER.search(old)):
                raise Problem("Citation edit is suspended in the unresolved numbering scope")
            links = edit.get("links", [])
            groups = links if links and isinstance(links[0], list) else [links] if links else []
            if new.count("{{cite}}") != len(groups) or groups and not scope:
                raise Problem("Provide one citation group per placeholder within a valid scope")
            existing = [(m, keys) for m, sc, keys, _ in raw_markers if start <= m.start() and m.end() <= end]
            if list(markers(new, protections(new))):
                raise Problem("Use placeholders for all rewritten citations")
            if edit.get("placement") and groups:
                adjacent = next(((m, keys) for m, sc, keys, _ in raw_markers if m.start() == end or
                                 end < m.start() <= end+2 and not text[end:m.start()].strip()), None)
                if adjacent:
                    keys = list(dict.fromkeys(canonical(library, link.get("record", link.get("key"))) for link in groups[0]))
                    if adjacent[1] == keys:
                        continue
                    raise Problem("A different citation already occupies the adjacent anchor")
            if existing and not groups and edit.get("action") not in {"uncertain", "contradicted"} and not edit.get("remove_citation"):
                raise Problem("Edit deletes an existing citation without an explicit decision")
            for group in groups:
                final = re.sub(TOKEN, "", new).replace("{{cite}}", "")
                reviewed = [link_check(root, link, library, cards, bindings, final) for link in group]
                new = new.replace("{{cite}}", event(start, end, scope, reviewed, edit.get("locator"), old), 1)
            accepted.append((start, end, new))
            changes.append({"start": start, "end": end, "old": old, "new": new, "reason": edit["reason"]})
        except (ValueError, KeyError, TypeError) as exc:
            del events[before_event:]
            pending.append({"status": "edit-rejected", "old": edit.get("old"), "reason": str(exc)})
    operations = list(accepted)
    for match, scope, keys, locator in raw_markers:
        if overlap(match.span(), [(a, b) for a, b, _ in accepted]) or scope in held:
            continue
        links = [{"record": key, "basis": "identity-only", "why": "Existing marker resolved against original bibliography or citation key", "proofs": []} for key in keys]
        operations.append((*match.span(), event(*match.span(), scope, links, locator, match.group())))

    def reading_offset(offset):
        for block, position in manuscript.note_calls.items():
            if block <= offset and "\n" not in text[block:offset]:
                return position, offset
        for key, note in notes.items():
            if note.start(2) <= offset < note.end():
                call = next((m for m in re.finditer(r"\[\^"+re.escape(key)+r"\](?!:)", text)
                             if not overlap(m.span(), protected)), None)
                if call:
                    return call.start(), offset
        return offset, offset

    order = sorted(events, key=lambda row: (*reading_offset(row["start"]), row["id"]))
    styles, numbers, entries, notes_out = {}, {}, {}, []
    for scope, spec in scope_data.items():
        if scope in held:
            entries[scope] = spec["old"].rstrip()
            continue
        group = [row for row in order if row["scope"] == scope]
        keys = list(OrderedDict.fromkeys(key for row in group for key in row["keys"]))
        if spec["include"] in {"all", "all-records"}:
            keys.extend(key for key in library["items"] if key not in keys)
        style_name = plan.get("style", "numeric")
        if manuscript.kind == ".tex":
            style_name = "latex"
        style = Style(root, style_name, keys, library["items"])
        styles[scope] = style
        numbers[scope] = {key: index for index, key in enumerate(keys, 1)}
        if style.name == "csl" and keys:
            style.render_csl([(row["id"], row["keys"], row["locator"]) for row in group])
        for row in group:
            row["marker"] = style.marker(row["keys"], numbers[scope], row["id"], row["locator"])
            if style.name == "footnote":
                notes_out.append(row["marker"] + ": " + "; ".join(style.entry(k) for k in row["keys"]))
        lines = style.entries(numbers[scope]) if keys else []
        entries[scope] = (("## " if manuscript.kind == ".md" else "") + spec["heading"] + "\n\n" +
                          "\n\n".join(lines)) if keys or spec["old"] else ""
        start, end = spec["bib"]
        if entries[scope] and manuscript.kind not in {".tex", ".jats", ".xml"}:
            value = ("\n\n" if start == end else "") + entries[scope] + "\n"
            operations.append((start, end, value))
        if style.name == "gb2015":
            pending.extend({"status": "style-review", "record": key, "type": library["items"][key].get("type")} for key in keys
                           if library["items"][key].get("type") not in {"article-journal", "book", "chapter", "paper-conference", "report", "thesis"})

    def render(text):
        return TOKEN.sub(lambda match: events[int(match[1])]["marker"], text)

    pieces, cursor, size = [], 0, 0
    for start, end, value in sorted(operations):
        if start < cursor:
            raise Problem("Overlapping output segments")
        literal = text[cursor:start]
        pieces.append(literal)
        size += len(literal)
        position, offset = 0, size
        for match in TOKEN.finditer(value):
            offset += match.start() - position
            row = events[int(match[1])]
            row["final_start"] = offset
            offset += len(row["marker"])
            row["final_end"] = offset
            row["block"] = text.count("\n", 0, row["start"])
            position = match.end()
        rendered = render(value)
        pieces.append(rendered)
        size += len(rendered)
        cursor = end
    pieces.append(text[cursor:])
    revised = "".join(pieces)
    if notes_out:
        if any(f"[^citesync-{row['id']}]" in text for row in events):
            raise Problem("New footnote ID conflicts with the manuscript")
        revised += "\n\n" + "\n".join(notes_out) + "\n"
    for change in changes:
        change["new"] = render(change["new"])
    for row in events:
        if revised[row["final_start"]:row["final_end"]] != row["marker"]:
            raise Problem("Marker offset failed round-trip")
    refs = "\n\n".join(value for value in entries.values() if value).rstrip() + "\n"
    native_entries = [(key, entries_line) for scope, style in styles.items()
                      for key, entries_line in zip(style.order, style.entries(numbers[scope]) if style.order else [])]
    return {"revised": revised, "references": refs, "citations": order, "changes": changes, "pending": pending,
            "held_scopes": sorted(held), "native_entries": native_entries, "numbers": numbers}
