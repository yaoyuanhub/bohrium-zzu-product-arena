"""Reconcile manifestations while preserving distinct reports and field provenance."""
import re
from difflib import SequenceMatcher
from collections import defaultdict
from library import norm, doi, load_library

ERRORS = (ValueError, TypeError, KeyError, OSError, IndexError, AttributeError)


def candidates(items):
    buckets=defaultdict(list)
    for key,row in items.items():
        title=norm(row.get("title",""))
        if title:
            buckets[("title",title)].append(key)
        if row.get("DOI"):
            buckets[("DOI",row["DOI"])].append(key)
        names=surnames(row)
        if names and year(row):
            buckets[("first-author/year",names[0]+"/"+year(row))].append(key)
    pairs=defaultdict(list)
    output=[]
    for (factor,value),keys in buckets.items():
        if len(keys)>30:
            output.append(dict(group=keys,matched=factor,reason="large bucket; compare identifiers and report versions"))
            continue
        for i,a in enumerate(keys):
            for b in keys[i+1:]:
                pairs[(a,b)].append(factor)
    for (a,b),matched in pairs.items():
        left,right=items[a],items[b]
        overlap=SequenceMatcher(None,norm(left.get("title","")),norm(right.get("title","")),autojunk=False).ratio()
        output.append(dict(keys=[a,b],matched=matched,title_similarity=round(overlap,3),conflicts=conflicts(left,right)))
    return output


def year(row):
    dates = row.get("issued", {}).get("date-parts") or [[]]
    return str((dates[0] or [""])[0])


def surnames(row):
    return [norm(a.get("family") or a.get("literal", "")) for a in row.get("author", [])]


def conflicts(a, b):
    fields = ("DOI", "title", "type", "container-title", "volume", "issue", "page", "number")
    def compare(f,value):
        if f in ("DOI","volume","issue","page","number"):
            return re.sub(r"\s+","",str(value).casefold()).replace("–","-").replace("—","-")
        return norm(value)
    found = [f for f in fields if a.get(f) and b.get(f) and compare(f,a[f]) != compare(f,b[f])]
    if year(a) and year(b) and year(a) != year(b):
        found.append("issued")
    x, y = surnames(a), surnames(b)
    if x[:min(len(x), len(y))] != y[:min(len(x), len(y))]:
        found.append("author")
    return found


def reconcile(plan, base, sources, issues):
    items, origins, actions = {}, {}, []
    for spec in plan.get("libraries", []):
        try:
            rows, loc = load_library([spec], base)
            if rows.keys() & items.keys():
                raise ValueError("duplicate namespaced record ID")
            items.update(rows)
            origins.update(loc)
        except ERRORS as exc:
            issues.append(dict(type="library-error", file=spec.get("file"), reason=str(exc)))
    aliases = {k:k for k in items}
    fields = {k:{f:k for f,v in row.items() if v and f != "id"} for k,row in items.items()}
    from field_evidence import revision
    for fix in plan.get("corrections", []) + plan.get("field_decisions", []):
        try:
            action=revision(fix,items,origins,plan,sources)
            key,field=action["key"],action["field"]
            if (field=="number" and items[key].get("type")=="article-journal" and "article-number" in items[key]):
                if str(items[key]["article-number"])!=str(action["before"]):
                    raise ValueError("two original article identifier fields disagree; resolve the input conflict first")
                items[key]["article-number"]=action["after"]
                fields[key]["article-number"]=action["proof"]
            items[key][field]=action["after"]
            fields[key][field]=action["proof"]
            actions.append(action)
        except ERRORS as exc:
            issues.append(dict(type="metadata-error",key=fix.get("record",fix.get("key")),field=fix.get("field"),
                               proposed=fix.get("after"),select=fix.get("select"),reason=str(exc)))

    # Relationships are constraints even if the supporting witness is missing.
    for key,item in items.items():
        if (item.get("type")=="article-journal" and item.get("number") and item.get("article-number")
                and str(item["number"])!=str(item["article-number"])):
            issues.append(dict(type="metadata-error",key=key,field="article-number",reason="Original number and article-number disagree.",
                               candidates=[item["number"],item["article-number"]]))
    related = set()
    merges = []
    for rule in plan.get("relations", []) + plan.get("merges", []):
        try:
            a, b = rule["keep"], rule["other"]
            if a == b or a not in items or b not in items:
                raise ValueError("unknown or identical record")
            if rule["reason"] == "same-work":
                merges.append(rule)
            else:
                related.add(frozenset((a,b)))
                proof = sources.proof(rule["proof"])
                actions.append(dict(rule, action="related-distinct", proof=proof))
        except ERRORS as exc:
            issues.append(dict(type="relationship-error", reason=str(exc), record=rule))

    def join(a, b, reason, proof=None):
        a, b = aliases[a], aliases[b]
        if a == b:
            return
        if any({aliases[x] for x in pair} == {a,b} for pair in related):
            raise ValueError("distinct publication versions")
        for field, val in items[b].items():
            if val and not items[a].get(field):
                items[a][field] = val
                fields[a][field] = fields[b][field]
        names, more = items[a].get("author", []), items[b].get("author", [])
        if len(more) > len(names) and more[:len(names)] == names:
            items[a]["author"] = more
            fields[a]["author"] = fields[b]["author"]
        for key in aliases:
            if aliases[key] == b:
                aliases[key] = a
        actions.append(dict(action="merge", keep=a, other=b, reason=reason, proof=proof))

    for rule in merges:
        try:
            a, b = rule["keep"], rule["other"]
            clashes = conflicts(items[aliases[a]], items[aliases[b]])
            if clashes and ("DOI" in clashes or not set(clashes) <= {"title","author","container-title"}
                            or not rule.get("bilingual_identity")):
                raise ValueError("conflicting fields: " + ", ".join(clashes))
            join(a, b, "same-work", sources.proof(rule["proof"]))
        except ERRORS as exc:
            issues.append(dict(type="merge-review", record=rule, reason=str(exc)))

    by_doi, by_title = defaultdict(list), defaultdict(list)
    for key,row in items.items():
        if aliases[key] != key:
            continue
        if row.get("title"):
            by_title[norm(row["title"])].append(key)
        if row.get("DOI"):
            if re.fullmatch(r"10\.\d{4,9}/[^\s]+", row["DOI"]):
                by_doi[row["DOI"]].append(key)
            else:
                issues.append(dict(type="invalid-doi", key=key, value=row["DOI"]))
    for identifier, keys in by_doi.items():
        if len(keys) < 2:
            continue
        bad = [(a,b) for i,a in enumerate(keys) for b in keys[i+1:]
               if conflicts(items[a],items[b]) or frozenset((a,b)) in related
               or not (items[a].get("title") and items[b].get("title"))]
        if bad:
            issues.append(dict(type="doi-conflict", doi=identifier, keys=keys, pairs=bad))
        else:
            for b in keys[1:]:
                join(keys[0], b, "same DOI and compatible metadata")
    for group in by_title.values():
        keys = list(dict.fromkeys(aliases[k] for k in group))
        if len(keys)>1:
            # Require agreement across the entire bucket; a DOI-less row must never bridge two DOIs.
            compared=[items[k] for k in keys]
            def publication_signature(r):
                return (r.get("type"),year(r),tuple(surnames(r)),norm(r.get("container-title","")),
                        norm(r.get("volume","")),str(r.get("page") or r.get("number") or "").replace("–","-"))
            sig=publication_signature(compared[0])
            if (sig[0]=="article-journal" and all(sig) and len(norm(compared[0]["title"]))>=12
                    and all(publication_signature(r)==sig for r in compared)
                    and not any(conflicts(items[a],items[b]) or {a,b}=={aliases[x] for x in pair}
                                for i,a in enumerate(keys) for b in keys[i+1:] for pair in (related or [()]))
                    and len({r["DOI"] for r in compared if r.get("DOI")})<=1):
                for b in keys[1:]:
                    join(keys[0],b,"same normalized title, ordered author surnames, year, journal, volume and page/article")
                continue
        if len(keys)>1 and any(frozenset((a,b)) not in related for i,a in enumerate(keys) for b in keys[i+1:]):
            issues.append(dict(type="title-collision", keys=keys))
    return items, origins, aliases, fields, actions

