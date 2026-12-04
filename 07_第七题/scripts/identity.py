"""Conservative, non-bridging publication identity."""
from copy import deepcopy
from itertools import combinations

from common import Problem, norm
from library import doi, import_file, names, year

IDENTITY = ("type", "container-title", "volume", "issue", "page", "article-number", "version", "status")


def compatible(a, b):
    if not norm(a.get("title", "")) or norm(a["title"]) != norm(b.get("title", "")):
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
            "positions": origin["field_locations"].get(field, []), "value": records[key]["item"].get(field)}


def build(root, specs):
    raw = {}
    namespaces = set()
    for spec in specs:
        if spec["ns"] in namespaces:
            raise Problem(f"Repeated library namespace {spec['ns']}")
        namespaces.add(spec["ns"])
        raw.update(import_file(root, spec))
    aliases, groups, decisions, conflicts = {}, {}, [], []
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
            if not compatible(raw[a]["item"], raw[b]["item"]):
                bad_dois.add(identifier)
                conflicts.append({"status": "doi-conflict", "keys": [a, b], "DOI": identifier})
    for key, row in raw.items():
        item = row["item"]
        matches = []
        if doi(item.get("DOI", "")) not in bad_dois:
            for keep, others in groups.items():
                proof = [reason(item, raw[other]["item"]) for other in others]
                if all(proof) and not any(doi(raw[other]["item"].get("DOI", "")) in bad_dois for other in others):
                    matches.append((keep, proof))
        if len(matches) != 1:
            if matches:
                conflicts.append({"status": "ambiguous-identity", "record": key, "keys": [x[0] for x in matches]})
            aliases[key] = key
            groups[key] = [key]
            continue
        keep, proof = matches[0]
        aliases[key] = keep
        decisions.append({"keep": keep, "other": key, "reason": proof[0],
                          "proof": [{"key": other, "basis": method} for other, method in zip(groups[keep], proof)]})
        groups[keep].append(key)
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
                elif before != value and not (field == "author" and names({"author": before})[:len(value)] == names({"author": value})):
                    conflicts.append({"status": "metadata-conflict", "record": keep, "other": other, "field": field})
        items[keep], field_decisions[keep] = item, fields
    return {"items": items, "raw": raw, "aliases": aliases, "decisions": decisions,
            "field_decisions": field_decisions, "conflicts": conflicts}


def resolve(library, key):
    if key in library["aliases"]:
        return library["aliases"][key]
    matches = {canonical for original, canonical in library["aliases"].items() if original.split("/", 1)[1] == key}
    if len(matches) != 1:
        raise Problem(f"Unknown or ambiguous reference key {key!r}")
    return matches.pop()
