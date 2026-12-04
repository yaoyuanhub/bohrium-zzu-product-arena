"""Build and check the public evidence links from written case artifacts."""
from collections import Counter
from pathlib import PurePosixPath

from common import Problem, source_id, stable_id


KEY_FIELDS = ("type", "title", "author", "editor", "issued", "published-online", "published-print",
              "container-title", "volume", "issue", "page", "article-number", "DOI")


def source_index(plan, library, bindings, registry):
    result = {}
    roles = {}
    for spec in plan.get("libraries", []):
        roles.setdefault(spec["file"],set()).add("bibliography-original")
    for name in plan.get("sources",[]):
        roles.setdefault(name,set()).add("scientific-original")
    if plan.get("draft"):
        roles.setdefault(plan["draft"],set()).add("editable-original")
    for name, fingerprint in plan.get("files",{}).items():
        ident = source_id(name,fingerprint)
        result[ident] = {"source_id":ident,"path":name,"snapshot_path":"audit/inputs/"+name,"sha256":fingerprint,
                         "medium":PurePosixPath(name).suffix.lower().lstrip("."),
                         "source_types":sorted(roles.get(name, {"case-material"})),
                         "versions":[bindings[name]["key"]] if name in bindings else []}
    for raw, row in library["raw"].items():
        origin = row["origin"]
        entry = result.get(origin["source_id"])
        canonical = library["aliases"][raw]
        if entry and canonical not in entry["versions"]:
            entry["versions"].append(canonical)
    for record, receipt in registry.items():
        if not receipt.get("file") or not receipt.get("sha256"):
            continue
        ident = source_id(receipt["file"],receipt["sha256"])
        retrieved = receipt.get("receipt")
        row = result.setdefault(ident,{"source_id":ident,"path":receipt["file"],"medium":"json",
                  "sha256":receipt["sha256"],"source_types":[],"versions":[],
                  "snapshot_path":"audit/"+receipt["file"] if retrieved else "audit/inputs/"+receipt["file"]})
        tags = set(row["source_types"]) | {"registry-receipt" if retrieved else "supplied-registry-metadata"}
        row["source_types"] = sorted(tags)
        if retrieved:
            row["receipt"] = retrieved
        row.setdefault("registry_matches",[]).append({"record":record,"status":receipt["status"],
                        "matched":bool(receipt.get("identity_matches"))})
        if receipt.get("identity_matches") and record not in row["versions"]:
            row["versions"].append(record)
    return result


def manuscript_anchor(manuscript, name, start, end):
    content = manuscript.text
    line = content.count("\n",0,start)+1
    result = {"path":name,"span":[start,end],"exact":content[start:end],"line":line,
              "prefix":content[max(0,start-45):start],"suffix":content[end:end+45]}
    if manuscript.kind in {".docx",".xml",".jats"} and 1 <= line <= len(manuscript.blocks):
        block = manuscript.blocks[line-1]
        result.update(part=block.part, block=line)
    if manuscript.kind == ".tex":
        result["medium"] = "tex"
    return result


def evidence_index(plan, library, bindings, registry, rendered, manuscript, written_refs):
    sources = source_index(plan,library,bindings,registry)
    records = {}
    for raw,row in library["raw"].items():
        origin, item = row["origin"],row["item"]
        ddi = origin["field_locations"].get("DOI",[])
        canonical = library["aliases"][raw]
        records[raw] = {"namespace":origin["namespace"],"original_key":origin["original_key"],
                        "canonical":canonical,"type":item.get("type"),"doi_raw":[f["raw"] for f in ddi],
                        "doi_normalized":item.get("DOI"),"source_id":origin["source_id"],"version":item.get("version")}
    effective_fields = {}
    for record, item in library["items"].items():
        current = {}
        for name in sorted(set(KEY_FIELDS)|{key for key in item if key!="id"}):
            decision = library["field_decisions"][record].get(name)
            if decision:
                current[name] = {**decision,"field_role":name,"state":decision.get("state","retained"),
                                 "requested_after":decision.get("requested_after"),
                                 "observed":decision.get("observed",[w.get("value") for w in decision["witnesses"]])}
            else:
                current[name] = {"record_id":record,"field_role":name,"state":"missing",
                                 "action":"missing","before":None,"after":None,"witnesses":[]}
        effective_fields[record] = current
    bibliography = {}
    prev = 0
    for scope,key,entry in rendered.get("bibliography_entries",[]):
        start = written_refs.find(entry,prev)
        if start < 0:
            raise Problem(f"Written bibliography is missing reviewed {scope}/{key}")
        ident = stable_id("entry",scope,key)
        bibliography[ident] = {"scope":scope,"canonical":key,"visible_entry":entry,
                               "path":"references.md","span":[start,start+len(entry)]}
        prev = start+len(entry)
    entries = {(row["scope"],row["canonical"]): key for key,row in bibliography.items()}
    observations, citations = {}, {}
    for row in rendered["citations"]:
        citation_links = []
        for link in row["links"]:
            obs = {}
            for checked in link.get("measurement_checks",[]):
                for witness in checked["witnesses"]:
                    candidate = witness["measurement"]
                    obs[candidate["obs_id"]] = candidate
            for calculation in link.get("calculations",[]):
                for operand in calculation["operands"]:
                    candidate = operand["measurement"]
                    obs[candidate["obs_id"]] = candidate
            observations.update(obs)
            backlink = entries.get((row["scope"],link["record"]))
            if not backlink:
                raise Problem(f"Citation to {link['record']} has no written bibliography entry in {row['scope']}")
            citation_links.append({"canonical":link["record"],"basis":link["basis"],"reason":link["why"],
                                   "claim":link.get("claim_text"),"claim_span":link.get("final_claim_span"),
                                   "observation_ids":list(obs),"bibliography_id":backlink,
                                   "proofs":link.get("proofs",[])})
        cite = str(row["id"])
        citations[cite] = {"citation_id":cite,"scope":row["scope"],"visible_marker":row["marker"],
                           "revised_span":[row["final_start"],row["final_end"]],"links":citation_links,
                           "original":manuscript_anchor(manuscript, plan["draft"],row["start"],row["end"]),
                           "native_location":row.get("native_location")}
    native_scopes = rendered.get("numbers", {})
    for entry in bibliography.values():
        canonical = entry["canonical"]
        entry["assigned_number"] = native_scopes.get(entry["scope"],{}).get(canonical)
        entry["citation_ids"] = [key for key,citation in citations.items() if citation["scope"] == entry["scope"]
                                 and any(link["canonical"] == canonical for link in citation["links"])]
    return {"sources":sources,"records":records,"effective_fields":effective_fields,
            "field_history":library["field_history"],"observations":observations,
            "citations":citations,"bibliography":bibliography,
            "counts":{"fields":dict(sorted(Counter(f["state"] for fields in effective_fields.values()
                                                  for f in fields.values()).items())),
                      "field_actions":dict(sorted(Counter(f["action"] for fields in effective_fields.values()
                                                  for f in fields.values()).items())),
                      "field_decisions":dict(sorted(Counter(f["state"] for f in library["field_history"]).items())),
                      "citation_groups":len(citations),"citation_links":sum(len(c["links"]) for c in citations.values()),
                      "observations":len(observations)}}
