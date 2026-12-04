"""Compile reviewed edits and citations in the manuscript's visible reading order."""
from collections import Counter, OrderedDict
from decimal import Decimal
import re

from common import Problem, exact, norm
from documents import select
from field_evidence import observed as observed_field
from formatting import Style, word_csl
from identity import resolve
from library import DOI, doi
from measurements import calculate, check_direct, clauses, expected_conditions, observed_text, proof_measurements, unit_name
from tex_structure import masked as masked_tex, parse as parse_tex, selected_segments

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


def link_check(root, link, library, cards, bindings, final, default_span, aliases=None):
    key = canonical(library, link.get("record", link.get("key")))
    basis, why = link.get("basis"), link.get("why")
    picks = link.get("evidence", link.get("proofs", []))
    if basis not in {"direct", "partial", "indirect", "identity-only"} or not isinstance(why, str) or not why.strip():
        raise Problem("Each cited record needs a valid basis and a reason")
    if basis != "identity-only" and not picks:
        raise Problem("Evidence-based citation requires selected source evidence")
    def witness(pick):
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
        proof = select(root, card, pick)
        proof["measurements"] = proof_measurements(proof, aliases)
        if pick.get("observation_id"):
            proof["measurements"] = [value for value in proof["measurements"] if value["obs_id"] == pick["observation_id"]]
            if len(proof["measurements"]) != 1:
                raise Problem("Observation ID could not be resolved in the selected source range")
        expected_unit = pick.get("unit") or pick.get("cell", {}).get("unit")
        if expected_unit and (not unit_name(expected_unit) or not any(value["unit"] == unit_name(expected_unit)
                                                                 for value in proof["measurements"])):
            raise Problem("Selected field or cell does not establish the requested unit")
        return proof

    spec = link.get("claim") or {}
    start, end = default_span
    if "quote" in spec or "statement" in spec:
        start, end = exact(final, spec.get("quote",spec.get("statement")), spec.get("location", spec))
        if start < default_span[0] or end > default_span[1]:
            raise Problem("Link claim is outside the citation placeholder's preceding text")
    else:
        relevant = [(offset, part) for offset, part in clauses(final[start:end]) if part.strip()]
        if relevant:
            offset, part = relevant[-1]
            start += offset
            end = start + len(part)
    claim = final[start:end]
    if not claim.strip():
        raise Problem("Citation placeholder needs a preceding claim")
    proofs = [witness(pick) for pick in picks]
    context_picks = link.get("context_evidence", [])
    if context_picks and not str(link.get("context_reason", "")).strip():
        raise Problem("Cross-clause context needs an explicit reason")
    context = [witness(pick) for pick in context_picks]
    conditions = expected_conditions(claim, spec, aliases) if link.get("calculations") else {}
    calculations = [calculate(rule, proofs, claim, conditions) for rule in link.get("calculations", [])]
    checks = check_direct(claim, spec, proofs, calculations, context, aliases) if basis in {"direct","partial","indirect"} else []
    if basis in {"partial", "indirect"} and not link.get("limitation"):
        raise Problem("Qualified support needs an explicit limitation")
    if link.get("previous_key") and (basis == "identity-only" or not link.get("version_reason") or canonical(library, link["previous_key"]) == key):
        raise Problem("Version replacement needs new claim evidence and a version reason")
    return dict(link, record=key, proofs=proofs, calculations=calculations, context_proofs=context,
                claim_text=claim, claim_span=[start, end], measurement_checks=checks)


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


def require_changed_measurements(old, final, groups, aliases):
    def identity(row):
        return (Decimal(row["value"]),row["unit"],row["statistical_role"],
                tuple((key,tuple(values)) for key,values in row["conditions"].items()))

    def values(text):
        for start, clause in clauses(text):
            for row in observed_text(clause,aliases):
                yield {**row,"span":[start+i for i in row["span"]]}

    previous = Counter(identity(value) for value in values(old))
    covered = []
    for group in groups:
        for link in group:
            offset = link["claim_span"][0]
            covered.extend((offset+a,offset+b) for check in link["measurement_checks"] for a,b in [check["claim"]["span"]])
            covered.extend((offset+a,offset+b) for calculation in link["calculations"] for a,b in [calculation["claim_span"]])
    for value in values(final):
        span = value["span"]
        if previous[identity(value)]:
            previous[identity(value)] -= 1
        elif not any(a <= span[0] and span[1] <= b for a,b in covered):
            raise Problem(f"New measurement {value['raw']} has no validated observation at its edited position")


def manuscript_fields(edit, old, final, library):
    updates = []
    for claim in edit.get("field_claims",[]):
        record = canonical(library,claim["record"])
        role = claim["field"]
        item = library["items"][record]
        decision = library["field_decisions"][record].get(role)
        if not decision or decision.get("state") != "applied" or not decision.get("witnesses"):
            raise Problem("Manuscript metadata update requires a verified field decision")
        before, after = claim["before_quote"],claim["after_quote"]
        prior_span = exact(old,before,claim.get("before_location"))
        revised_span = exact(final,after,claim.get("after_location"))
        def parse(phrase):
            return observed_field(role,{"header_position":True,"quote":phrase,"context":phrase},item)
        if parse(before) != decision["before"] or parse(after) != item.get(role):
            raise Problem("Manuscript metadata wording disagrees with its checked field values")
        updates.append({"canonical":record,"field_role":role,"before_span":list(prior_span),
                        "after_span":list(revised_span),"before":before,"after":after,
                        "observed":decision["observed"],"sources":[w["source_id"] for w in decision["witnesses"]]})
    return updates


def compile_document(root, manuscript, plan, library, cards, bindings, inspect_only=False):
    text = manuscript.text
    if OPEN in text or CLOSE in text:
        raise Problem("Manuscript contains reserved internal delimiters")
    protected = protections(text, manuscript.protected, tex=manuscript.kind == ".tex")
    tex = None
    if manuscript.kind == ".tex":
        tex = parse_tex(text)
        masked = masked_tex(text)
        hidden = "".join("x" if original != masked[i] else "." for i, original in enumerate(text))
        protected = sorted(set([*protected, *(match.span() for match in re.finditer(r"x+", hidden))]))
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
    tex_sections = tex and tex["biblatex"] and not plan.get("bibliographies")
    split_segments = {}
    if tex_sections:
        for row in tex["sections"]:
            if row["kind"] == "refsection":
                scope_data[row["scope"]] = {"body": tuple(row["body"]), "bib": (len(text), len(text)), "old": "",
                                           "heading": "References (" + row["scope"] + ")", "include": "cited"}
        split_segments = selected_segments(tex, plan.get("tex_bibliography"))
        for name, row in split_segments.items():
            scope_data[name] = {"body": tuple(row["body"]), "bib": (len(text), len(text)), "old": "",
                                "heading": "References (" + name + ")", "include": "cited"}
    tables = [s["bib"] for s in scope_data.values()]
    for row in plan.get("noncitations", []):
        if not row.get("reason"):
            raise Problem("noncitations require reasons")
        excludes.append(exact(text, row["quote"], row.get("location", row)))
    labels = {scope: recover(spec, library, plan.get("old_labels", {}).get(scope, {})) for scope, spec in scope_data.items()}
    held, pending, events, edits, changes = set(), [], [], [], []
    pending.extend({"status": "duplicate-footnote-definition", "note": key} for key in sorted(duplicate_notes))
    raw_markers, scanned = [], []

    def which(start, end, requested=None):
        matches = [scope for scope, spec in scope_data.items() if spec["body"][0] <= start and end <= spec["body"][1]]
        active_segments = [scope for scope in matches if scope in split_segments]
        if active_segments:
            matches = active_segments
        elif tex_sections and any(overlap((start, end), [tuple(row["body"])]) for row in split_segments.values()):
            matches = []
        if tex_sections and len(matches) > 1 and "main" in matches:
            matches.remove("main")
        if tex_sections and "main" in matches and any(overlap((start, end), [tuple(row["body"])])
                for row in tex["sections"] if row["kind"] == "refsection"):
            matches.remove("main")
        if requested:
            if requested not in matches:
                raise Problem("Requested scope does not contain edit location")
            return requested
        return matches[0] if len(matches) == 1 else None

    for match in MARKER.finditer(text):
        if overlap(match.span(), tables):
            continue
        scope = which(*match.span())
        row = {"id": f"{scope or 'outside'}:{match.start()}-{match.end()}", "scope": scope,
               "start": match.start(), "end": match.end(), "text": match.group(), "keys": [],
               "candidates": {}, "labels": [], "state": "resolved", "reason": None}
        scanned.append(row)
        if scope is None:
            if not overlap(match.span(), excludes):
                pending.append({"status": "citation-outside-scope", "offset": match.start(), "marker": match.group()})
                row["state"] = "outside-scope"
            else:
                row["state"] = "excluded"
            continue
        if overlap(match.span(), excludes):
            if overlap(match.span(), manuscript.protected):
                row.update(state="protected", reason="Native complex paragraph contains a potentially linked marker")
            else:
                row["state"] = "excluded"
            continue
        try:
            kind, keys, locator = unpack(match)
            row["labels"] = keys
            old, conflict = labels[scope]
            if kind == "number":
                row["candidates"] = {key: old[key] for key in keys if key in old}
                if any(key in conflict or key not in old for key in keys):
                    raise Problem("Original numbered entry has no unique publication identity")
                keys = [old[key] for key in keys]
            else:
                keys = [canonical(library, key) for key in keys]
            row["keys"] = keys
            raw_markers.append((match, scope, keys, locator))
        except (ValueError, KeyError) as exc:
            row.update(state="unresolved", reason=str(exc))

    if inspect_only:
        return scanned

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
    staged = []
    for edit in edits:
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
            if overlap((start, end), [*excludes, *tables]):
                raise Problem("Edit overlaps a protected range or bibliography")
            scope = which(start, end, edit.get("scope"))
            links = edit.get("links", [])
            groups = links if links and isinstance(links[0], list) else [links] if links else []
            if new.count("{{cite}}") != len(groups) or groups and not scope:
                raise Problem("Provide one citation group per placeholder within a valid scope")
            touched = [row for row in scanned if row["state"] != "excluded" and overlap((start, end), [(row["start"], row["end"])])]
            if any(not start <= row["start"] < row["end"] <= end for row in touched):
                raise Problem("Edit covers only part of an original citation marker")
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
            segments = new.split("{{cite}}")
            final = "".join(segments)
            reviewed, offset = [], 0
            for group_number, (group, segment) in enumerate(zip(groups, segments), 1):
                end_claim = offset+len(segment)
                if not group:
                    raise Problem(f"Citation placeholder {group_number} has an empty group")
                reviewed_group = []
                for link in group:
                    try:
                        reviewed_group.append(link_check(root, link, library, cards, bindings, final, (offset, end_claim),
                                                         plan.get("observation_aliases")))
                    except (ValueError, KeyError, TypeError) as exc:
                        raise Problem(f"Placeholder {group_number}, record {link.get('record', link.get('key'))}: {exc}") from exc
                reviewed.append(reviewed_group)
                offset = end_claim
            adjudicated = marker_actions(touched, reviewed, edit)
            require_changed_measurements(old,final,reviewed,plan.get("observation_aliases"))
            field_claims = manuscript_fields(edit,old,final,library)
            staged.append({"start": start, "end": end, "scope": scope, "edit": edit, "groups": reviewed,
                           "marker_actions": adjudicated,"field_claims":field_claims})
        except (ValueError, KeyError, TypeError) as exc:
            pending.append({"status": "edit-rejected", "old": edit.get("old"), "reason": str(exc)})
    rejected = set()
    for i, first in enumerate(staged):
        for j in range(i+1, len(staged)):
            second = staged[j]
            if overlap((first["start"], first["end"]), [(second["start"], second["end"])]):
                rejected.update((i, j))
    for index in sorted(rejected):
        decision = staged[index]
        pending.append({"status": "edit-rejected", "old": decision["edit"]["old"], "offset": decision["start"],
                        "reason": "Competing edits overlap the same source range"})
    staged = [decision for i, decision in enumerate(staged) if i not in rejected]
    certified = {action["marker"] for decision in staged for action in decision["marker_actions"]}
    for row in scanned:
        if row["state"] == "protected" or row["state"] == "unresolved" and row["id"] not in certified:
            held.add(row["scope"])
            pending.append({"status": "numbering-scope-held", "scope": row["scope"], "offset": row["start"],
                            "marker": row["text"], "marker_id": row["id"], "reason": row["reason"]})

    operations, accepted, applied_actions = [], [], {}
    for decision in staged:
        start, end, scope = decision["start"], decision["end"], decision["scope"]
        edit = decision["edit"]
        groups, actions = decision["groups"], decision["marker_actions"]
        if scope in held and (groups or actions):
            pending.append({"status": "citation-edit-held", "scope": scope, "offset": start, "old": edit["old"],
                            "reason": "Unresolved markers remain in the same numbering scope"})
            continue
        pieces = edit["new"].split("{{cite}}")
        compiled = [pieces[0]]
        for i, (group, piece) in enumerate(zip(groups, pieces[1:]), 1):
            compiled.extend((event(start, end, scope, group, edit.get("locator"), edit["old"]), piece))
            for action in actions:
                if action.get("placeholder") == i:
                    action["citation_id"] = events[-1]["id"]
        new = "".join(compiled)
        operations.append((start, end, new))
        accepted.append((start, end))
        changes.append({"start":start,"end":end,"old":edit["old"],"new":new,"reason":edit["reason"],
                        "field_claims":decision["field_claims"]})
        applied_actions.update({action["marker"]: action for action in actions})

    for match, scope, keys, locator in raw_markers:
        if overlap(match.span(), accepted) or scope in held:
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
    styles, numbers, entries, notes_out, native_notes = {}, {}, {}, [], {}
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
            if manuscript.kind == ".docx":
                style.display = {i: word_csl(fragment) for i, fragment in style.display.items()}
                style.bibliography = [word_csl(fragment) for fragment in style.bibliography]
        for row in group:
            row["marker"] = style.marker(row["keys"], numbers[scope], row["id"], row["locator"])
            if style.name == "footnote":
                definition = "; ".join(style.entry(k) for k in row["keys"])
                if manuscript.kind == ".docx":
                    native_notes[row["marker"]] = definition
                else:
                    notes_out.append(row["marker"] + ": " + definition)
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
        position, offset, visible = 0, size, 0
        for match in TOKEN.finditer(value):
            claim_base = offset-visible
            offset += match.start() - position
            visible += match.start()-position
            row = events[int(match[1])]
            row["final_start"] = offset
            for link in row["links"]:
                if "claim_span" in link:
                    link["final_claim_span"] = [claim_base+point for point in link["claim_span"]]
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
    for row in scanned:
        action = applied_actions.get(row["id"])
        if action:
            row["decision"] = action
            if "citation_id" in action:
                citation = events[action["citation_id"]]
                action["final"] = {key: citation[key] for key in ("marker", "final_start", "final_end", "keys")}
        row["held"] = row["scope"] in held and row["state"] != "excluded"
    refs = "\n\n".join(value for value in entries.values() if value).rstrip() + "\n"
    bibliography_entries = [(scope,key,entry) for scope, style in styles.items()
                            for key, entry in zip(style.order, style.entries(numbers[scope]) if style.order else [])]
    native_entries = [(key, entry) for _,key,entry in bibliography_entries]
    return {"revised": revised, "references": refs, "citations": order, "changes": changes, "pending": pending,
            "original_markers": scanned, "native_notes": native_notes,
            "held_scopes": sorted(held), "native_entries": native_entries, "numbers": numbers,
            "bibliography_entries":bibliography_entries}


def marker_actions(touched, groups, edit):
    provided = edit.get("marker_actions", [])
    if not touched and not provided:
        return []
    if any(row["state"] in {"protected", "outside-scope"} for row in touched):
        raise Problem("Original marker cannot be taken over at this location")
    if not provided:
        if not groups and edit.get("remove_citation"):
            provided = [{"marker": row["id"], "action": "remove"} for row in touched]
        elif len(touched) == len(groups) == 1:
            provided = [{"marker": touched[0]["id"], "action": "replace", "placeholder": 1}]
        else:
            raise Problem("Original markers need an explicit replacement or removal decision")
    sources = {row["id"]: row for row in touched}
    seen, result = set(), []
    for action in provided:
        key, kind = action["marker"], action["action"]
        if key not in sources or key in seen:
            raise Problem("Marker decision must uniquely cover a complete original citation")
        reason = action.get("reason", edit.get("reason", "")).strip()
        if not reason:
            raise Problem("Marker decision requires a reason")
        if kind == "replace":
            position = action.get("placeholder")
            if type(position) is not int or not 1 <= position <= len(groups):
                raise Problem("Marker replacement requires a valid placeholder")
            if sources[key]["state"] == "unresolved" and any(
                    link["basis"] != "direct" or not link["proofs"] for link in groups[position-1]):
                raise Problem("An unresolved original marker requires verified direct evidence")
        elif kind != "remove" or not (action.get("reason") or edit.get("remove_citation")):
            raise Problem("Marker removal needs explicit authorization and a reason")
        seen.add(key)
        result.append({**action, "reason": reason})
    if seen != sources.keys():
        raise Problem("An original citation is missing a replacement or removal decision")
    return result
