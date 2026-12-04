"""Conservative, non-bridging publication identity."""
from copy import deepcopy
from itertools import combinations
import re

from common import Problem, inside, norm
from documents import extract, select
from library import doi, import_file, names, year

IDENTITY = ("type", "container-title", "volume", "issue", "page", "article-number", "version", "status")
RELATIONS = {
    "preprint-final": r"preprint|accepted manuscript|version of record|预印本|正式版",
    "conference-journal": r"conference|proceedings|extended journal|会议版|期刊版",
    "supplement": r"supplement|appendix|补充材料|增刊",
    "correction-of": r"correction|corrigendum|erratum|勘误|更正",
    "retraction-of": r"retract(?:ion|ed)|withdraw(?:al|n)|撤稿|撤回",
    "different-version": r"different (?:publication )?(?:versions?|editions?)|separate (?:versions?|editions?)|不同(?:版本|版次)|分别出版",
    "distinct": r"distinct|different (?:publications?|records?|versions?|editions?)|separate (?:publications?|records?|versions?|editions?)|不同(?:出版|条目|版本)|分别出版",
}
SAME_EDITION = re.compile(r"same (?:article|publication|version|edition|record)|(?:translation|alternate|parallel|bilingual) title|同一(?:篇|文章|版|条目)|双语题名|平行题名|译名", re.I)


def compatible(a, b, check_title=True):
    if check_title and (not norm(a.get("title", "")) or norm(a["title"]) != norm(b.get("title", ""))):
        return False
    x, y = names(a), names(b)
    if x and y and x[:min(len(x), len(y))] != y[:min(len(x), len(y))]:
        return False
    if year(a) and year(b) and year(a) != year(b):
        return False
    for field in IDENTITY:
        left, right = a.get(field), b.get(field)
        if field == "type" and "document" in {left, right}:
            continue
        if left and right and norm(left) != norm(right):
            return False
    return True


def signature(item):
    values = (norm(item.get("title", "")), names(item), year(item), norm(item.get("container-title", "")),
              item.get("volume"), item.get("article-number") or item.get("page"))
    return values if all(values) else None


def reason(a, b):
    if not compatible(a, b):
        return None
    left, right = doi(a.get("DOI", "")), doi(b.get("DOI", ""))
    if left and right:
        return "same-doi" if left == right else None
    if signature(a) and signature(a) == signature(b):
        return "joint-identity"
    return None


def field_witness(records, key, field):
    origin = records[key]["origin"]
    return {"file": origin["file"], "sha256": origin["sha256"], "source_key": key, "field": field,
            "source_id":origin["source_id"], "record_id":key, "field_role":field,
            "positions": origin["field_locations"].get(field, []), "value": records[key]["item"].get(field)}


def decision_sources(plan):
    for name in ("relations", "merges"):
        for row in plan.get(name, []):
            if not isinstance(row, dict):
                continue
            proof = row.get("proof", [])
            for witness in proof if isinstance(proof, list) else [proof]:
                if isinstance(witness, dict) and isinstance(witness.get("file"), str):
                    yield witness["file"]


def identity_proof(root, proof, raw, cards, pair, pattern):
    witnesses = []
    text = []
    linked = set()
    for selector in proof if isinstance(proof, list) else [proof]:
        if isinstance(selector, str):
            key, sep, field = selector.rpartition("#")
            selector = {"source_key": key, "field": field} if sep else {}
        if not isinstance(selector, dict):
            raise Problem("Identity proof needs an actual original field or a document selection")
        if "source_key" in selector:
            source_key = selector["source_key"]
            if source_key not in pair:
                raise Problem("Identity field proof does not belong to either record")
            witness = field_witness(raw, source_key, selector["field"])
            if not witness["positions"]:
                raise Problem("Identity field proof has no original position")
            linked.add(source_key)
            text.append(str(witness["value"]))
        else:
            if "card" in selector:
                candidates = [cards[selector["card"]]]
            else:
                file = selector["file"]
                candidates = [card for card in cards.values() if card["original"] == file]
                if not candidates:
                    if not inside(root, file).is_file():
                        raise Problem(f"Original identity proof file is missing: {file}")
                    try:
                        candidates, _ = extract(root, file)
                    except OSError as exc:
                        raise Problem(f"Cannot read identity proof file {file}: {exc.strerror or type(exc).__name__}") from exc
            if not selector.get("quote"):
                raise Problem("Document identity proof requires an exact quote")
            location = selector.get("location", selector)
            pick = {"quote": selector["quote"], **{key: location[key] for key in ("prefix", "suffix", "occurrence", "start") if key in location}}
            matches = []
            for card in candidates:
                if "page" in selector and selector["page"] != card["page"]:
                    continue
                if "file" in selector and selector["file"] != card["original"]:
                    continue
                try:
                    matches.append(select(root, card, pick))
                except Problem:
                    continue
            if len(matches) != 1:
                raise Problem("Identity quote must resolve to one document location")
            witness = matches[0]
            text.append(witness["quote"])
        witnesses.append(witness)
    content = "\n".join(text)
    if not witnesses or not pattern.search(content):
        raise Problem("Original proof does not state the requested publication relationship")
    titles = {key: norm(raw[key]["item"].get("title", "")) for key in pair}
    for key in pair:
        if re.search(r"(?<![\w/.-])"+re.escape(key)+r"(?![\w/.-])", content):
            linked.add(key)
        other_title = next(value for other, value in titles.items() if other != key)
        if len(titles[key]) >= 12 and titles[key] not in other_title and titles[key] in norm(content):
            linked.add(key)
    if linked != set(pair):
        raise Problem("Original proof does not uniquely identify both raw publication records")
    return witnesses


def build(root, specs, relations=(), merges=(), available_cards=()):
    raw = {}
    namespaces = set()
    for spec in specs:
        if spec["ns"] in namespaces:
            raise Problem(f"Repeated library namespace {spec['ns']}")
        namespaces.add(spec["ns"])
        raw.update(import_file(root, spec))
    aliases = {key: key for key in raw}
    groups = {key: [key] for key in raw}
    decisions, conflicts, reviewed = [], [], []
    cards = {card["id"]: card for card in available_cards}
    disallow, explicit = set(), {}
    for kind, rows in (("relation", relations), ("merge", merges)):
        for request in rows:
            if not isinstance(request, dict):
                conflicts.append({"status": "identity-decision-rejected", "decision": kind, "reason": "Identity decision must be an object"})
                continue
            keep, other = request.get("keep"), request.get("other")
            reason_text = request.get("reason", "")
            relation = request.get("kind", reason_text)
            report = {"decision": kind, "keep": keep, "other": other, "reason": reason_text}
            if kind == "relation":
                report["kind"] = relation
            try:
                if not isinstance(keep, str) or not isinstance(other, str) or keep == other or keep not in raw or other not in raw:
                    raise Problem("Provide two distinct known raw publication keys")
                pair = frozenset((keep, other))
                if not isinstance(reason_text, str) or not reason_text.strip():
                    raise Problem("Identity decision requires a reason")
                if kind == "relation":
                    if relation not in RELATIONS:
                        raise Problem("Unknown non-merge relationship kind")
                    disallow.add(pair)
                    pattern = re.compile(RELATIONS[relation], re.I)
                else:
                    if pair in disallow:
                        raise Problem("An explicit separate-publication decision prevents this merge")
                    if pair in explicit:
                        raise Problem("The same publication pair already has an explicit merge decision")
                    left, right = raw[keep]["item"], raw[other]["item"]
                    doi_left, doi_right = doi(left.get("DOI", "")), doi(right.get("DOI", ""))
                    if doi_left and doi_right and doi_left != doi_right or not compatible(left, right, check_title=False):
                        raise Problem("The two records have incompatible identifiers or material publication fields")
                    pattern = SAME_EDITION
                report["proof"] = identity_proof(root, request["proof"], raw, cards, pair, pattern)
                report["status"] = "accepted"
                if kind == "merge":
                    explicit[pair] = report
            except (OSError, ValueError, KeyError, TypeError) as exc:
                report.update(status="pending", detail=str(exc))
                conflicts.append({"status": "identity-decision-rejected", "decision": kind, "keys": [keep, other], "reason": str(exc)})
            reviewed.append(report)
    bad_dois = set()
    by_doi = {}
    for key, row in raw.items():
        identifier = doi(row["item"].get("DOI", ""))
        if identifier:
            by_doi.setdefault(identifier, []).append(key)
        elif row["item"].get("DOI"):
            conflicts.append({"status": "identifier-review", "record": key})
    for identifier, keys in by_doi.items():
        for a, b in combinations(keys, 2):
            if frozenset((a, b)) not in explicit and frozenset((a, b)) not in disallow and not compatible(raw[a]["item"], raw[b]["item"]):
                bad_dois.add(identifier)
                conflicts.append({"status": "doi-conflict", "keys": [a, b], "DOI": identifier})
    def pair_basis(first, second):
        pair = frozenset((first, second))
        if pair in disallow:
            return None
        if pair in explicit:
            return "explicit-same-edition"
        a, b = raw[first]["item"], raw[second]["item"]
        if any(doi(item.get("DOI", "")) in bad_dois for item in (a, b)):
            return None
        return reason(a, b)

    def combine(keep, other, methods, adjudication=None):
        for key in groups[other]:
            aliases[key] = keep
        groups[keep].extend(groups.pop(other))
        record = {"keep": keep, "other": other, "reason": methods[0]["basis"], "proof": methods}
        if adjudication:
            record["adjudication"] = adjudication
        decisions.append(record)

    def group_methods(keep, other):
        return [{"key": left, "other": right, "basis": pair_basis(left, right)}
                for left in groups[keep] for right in groups[other]]

    chosen = set()
    for report in explicit.values():
        keep, other = aliases[report["keep"]], aliases[report["other"]]
        if keep == other:
            continue
        methods = group_methods(keep, other)
        if not all(method["basis"] for method in methods) or other in chosen:
            report.update(status="pending", detail="Merge conflicts with an existing publication group or preferred key")
            disallow.add(frozenset((report["keep"], report["other"])))
            conflicts.append({"status": "identity-decision-rejected", "decision": "merge",
                              "keys": [report["keep"], report["other"]], "reason": report["detail"]})
            continue
        combine(keep, other, methods, report)
        chosen.add(keep)

    candidates = {}
    ambiguous = set()
    for key, row in raw.items():
        item = row["item"]
        if not doi(item.get("DOI", "")):
            matches = [other for other in raw if other != key and doi(raw[other]["item"].get("DOI", ""))
                       and pair_basis(key, other)]
            if len({doi(raw[other]["item"]["DOI"]) for other in matches}) > 1 and aliases[key] == key and len(groups[key]) == 1:
                candidates[key] = matches
                ambiguous.add(key)
                conflicts.append({"status": "ambiguous-identity", "record": key, "keys": matches})
    ordered = sorted(groups, key=lambda key: key not in chosen)
    for i, other in enumerate(ordered):
        if other not in groups or other in ambiguous or other in chosen:
            continue
        matches = []
        for keep in ordered[:i]:
            if keep not in groups or keep in ambiguous:
                continue
            methods = group_methods(keep, other)
            if all(method["basis"] for method in methods):
                matches.append((keep, methods))
        if len(matches) == 1:
            keep, methods = matches[0]
            combine(keep, other, methods)
        elif matches:
            candidates[other] = [keep for keep, _ in matches]
            conflicts.append({"status": "ambiguous-identity", "record": other, "keys": candidates[other]})
    items, field_decisions = {}, {}
    for keep, group in groups.items():
        item = deepcopy(raw[keep]["item"])
        fields = {}
        for field, value in item.items():
            if field == "id":
                continue
            witness = field_witness(raw, keep, field)
            action = "inferred" if not witness["positions"] else "carried"
            if field in {"DOI", "page"} and witness["positions"] and len(witness["positions"]) == 1 and value != witness["positions"][0]["raw"]:
                action = "normalized"
            fields[field] = {"record_id": keep, "field": field, "before": value, "after": value,
                             "action": action, "witnesses": [witness] if witness["positions"] else [],
                             "reason": "Imported from original record" if witness["positions"] else "Source has no explicit type"}
        for other in group[1:]:
            for field, value in raw[other]["item"].items():
                if field == "id" or field not in raw[other]["origin"]["field_locations"]:
                    continue
                before = item.get(field)
                author_prefix = field == "author" and before and len(value) > len(before) and names({"author": value})[:len(before)] == names({"author": before})
                inferred_type = field == "type" and fields[field]["action"] == "inferred"
                if not before or author_prefix or inferred_type:
                    item[field] = deepcopy(value)
                    fields[field] = {"record_id": keep, "field": field, "before": before, "after": value,
                                     "action": "inherited", "witnesses": [field_witness(raw, other, field)],
                                     "reason": "Missing field or complete author list from confirmed same version"}
                elif (before != value and not (field == "title" and frozenset((keep, other)) in explicit)
                      and not (field == "author" and names({"author": before})[:len(value)] == names({"author": value}))):
                    conflicts.append({"status": "metadata-conflict", "record": keep, "other": other, "field": field})
        items[keep], field_decisions[keep] = item, fields
    return {"items": items, "raw": raw, "aliases": aliases, "decisions": decisions,
            "publication_review": reviewed, "identity_candidates": candidates,
            "field_decisions": field_decisions, "field_history": [], "conflicts": conflicts}


def resolve(library, key):
    if key in library["aliases"]:
        return library["aliases"][key]
    matches = {canonical for original, canonical in library["aliases"].items() if original.split("/", 1)[1] == key}
    if len(matches) != 1:
        raise Problem(f"Unknown or ambiguous reference key {key!r}")
    return matches.pop()
