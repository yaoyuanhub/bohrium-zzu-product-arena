"""Validate that a witness independently supports a specific field and value."""
from copy import deepcopy
from datetime import datetime, timezone
import re
from urllib.error import URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from time import monotonic

from common import Problem, dump, inside, load, norm, sha, source_id, unique
from documents import header_matches, select
from identity import compatible, field_witness, resolve
from library import DOI, doi, import_file, normalized

LABELS = {
    "volume": r"Volume|Vol\.?|卷(?:号)?", "issue": r"Issue|No\.?|期(?:号)?",
    "article-number": r"Article(?:\s+(?:number|no\.?|ID))?|文章号",
    "page": r"pages?|pp\.?|起止页|页码", "DOI": "DOI", "title": r"Title|题名",
    "container-title": r"Journal|期刊", "publisher": r"Publisher|出版社",
    "author": r"Authors?|作者", "editor": r"Editors?|编者"
}


def registry(root, work, library, paths, check=False, limit=8):
    status = {key: {"status": "library-only"} for key in library["items"]}
    for key, item in library["items"].items():
        if item.get("DOI") and not doi(item["DOI"]):
            status[key] = {"status": "identifier-review"}
    supplied = [(name, inside(root, name)) for name in paths]
    base = "https://api.crossref.org/works/"
    start = monotonic()
    if check:
        folder = work / "registry"
        folder.mkdir(exist_ok=True)
        for count, (key, item) in enumerate(library["items"].items(), 1):
            identifier = doi(item.get("DOI", ""))
            if not identifier:
                continue
            if count > limit or monotonic() - start > 25:
                status[key] = {"status": "lookup-deferred"}
                continue
            url = base + quote(identifier, safe="")
            try:
                import json
                with urlopen(Request(url, headers={"User-Agent": "citation-sync/1.0"}), timeout=3) as response:
                    raw = response.read(1_000_001)
                    if response.status != 200 or len(raw) > 1_000_000:
                        raise Problem("Unexpected registry response")
                    json.loads(raw, object_pairs_hook=unique)
                    name = f"registry/response-{count}.json"
                    file = work / name
                    file.write_bytes(raw)
                    dump(file.with_suffix(".receipt.json"), {"url": url, "retrieved": datetime.now(timezone.utc).isoformat(), "sha256": sha(file)})
                    supplied.append((name, file))
            except (OSError, URLError, ValueError) as exc:
                status[key] = {"status": "lookup-unconfirmed", "reason": str(exc)}
    if not supplied:
        return status
    for i, (name, path) in enumerate(supplied, 1):
        incoming = import_file(path.parent, {"file": path.name, "ns": f"registry{i}", "format": "json"})
        for key, item in library["items"].items():
            identifier = doi(item.get("DOI", ""))
            matches = [row for row in incoming.values() if identifier and doi(row["item"].get("DOI", "")) == identifier]
            if not matches:
                continue
            if len(matches) != 1 or not item.get("type") or item["type"] != matches[0]["item"].get("type") or (
                not norm(item.get("title", "")) or norm(item["title"]) != norm(matches[0]["item"].get("title", ""))
            ):
                status[key] = {"status": "metadata-conflict", "file": name, "sha256": sha(path)}
                continue
            origin = matches[0]["origin"]
            proposed = matches[0]["item"].copy()
            proposed.pop("id")
            agrees = compatible(item, matches[0]["item"])
            status[key] = {"status": "registry-matched" if agrees else "metadata-conflict",
                           "identity_matches": True, "file": name, "sha256": sha(path),
                           "positions": origin["field_locations"], "fields": proposed,
                           "receipt": load(path.with_suffix(".receipt.json")) if path.with_suffix(".receipt.json").exists() else None}
    return status


def binding_index(cards, library, bindings):
    grouped = {}
    for card in cards:
        grouped.setdefault(card["original"], []).append(card)
    result, pending = {}, []
    for source, entries in grouped.items():
        candidates = [key for key, item in library["items"].items() if header_matches(entries, item)]
        if source in bindings:
            chosen = resolve(library, bindings[source])
            if candidates and chosen not in candidates:
                pending.append({"status": "source-binding-conflict", "source": source, "candidates": candidates})
            elif all(card["kind"] == "record" for card in entries) or chosen in candidates or not candidates and not any(
                doi(m.group().rstrip(".")) and doi(m.group().rstrip(".")) != doi(library["items"][chosen].get("DOI", ""))
                for card in entries[:5] for m in DOI.finditer(card["quote"]) if card.get("page") in (None, 1)
            ):
                result[source] = {"key": chosen, "basis": "original-header-match" if candidates == [chosen] else "case-or-agent-binding"}
            else:
                pending.append({"status": "source-binding-conflict", "source": source, "candidates": candidates})
        elif len(candidates) == 1:
            result[source] = {"key": candidates[0], "basis": "original-header-match"}
        elif len(candidates) > 1:
            pending.append({"status": "ambiguous-source", "source": source, "candidates": candidates})
    return result, pending


def observed(field, proof, item):
    if "field" in proof:
        if proof["field"] != field:
            raise Problem("Structured witness carries a different field role")
        return normalized(field, proof["value"], "json")
    if not proof.get("header_position"):
        raise Problem("Text field witness must come from the first-page header region")
    quote, context = proof["quote"], proof["context"]
    label = LABELS.get(field)
    if not label:
        raise Problem(f"Use a typed record witness for {field}")
    if field == "DOI":
        pattern = rf"(?i)(?<!\w)(?:{label})\s*[:=]?\s*({DOI.pattern})(?![\w./])"
    elif field in {"volume", "issue", "article-number", "page"}:
        pattern = rf"(?i)(?<!\w)(?:{label})\s*[:=#]?\s*([A-Za-z]*\d+(?:[-–]\d+)?)(?![\w-])"
    else:
        pattern = rf"(?im)^\s*(?:{label})\s*[:：]\s*([^\n]+)"
    matches = list(re.finditer(pattern, context))
    if not matches and field in {"volume", "issue", "article-number"}:
        journal = item.get("container-title", "")
        journal_pattern = re.escape(journal) if journal else r"(?!)"
        layout = re.compile(rf"(?i)\b{journal_pattern}\s+(\d+)\s*\((\d+)\)\s*:\s*([A-Za-z]?\d{{5,}})(?![\w-])")
        matches = list(layout.finditer(context)) if re.search(r"(?im)^\s*(?:Citation|Cite this article)\s*:", context) else []
        index = {"volume": 1, "issue": 2, "article-number": 3}[field]
        if not matches and field != "issue":
            layout = re.compile(r"(?m)^\s*[A-Za-z][A-Za-z. &-]{2,80}\s+(\d+),\s*(\d{6})\s*\(\d{4}\)\s*$")
            matches = list(layout.finditer(context))
            index = 1 if field == "volume" else 2
    else:
        index = 1
    matches = [match for match in matches if match.group().strip() in quote]
    if len(matches) != 1:
        raise Problem("Selected text must contain one complete, unambiguous field in context")
    value = matches[0].group(index).strip()
    if field in {"author", "editor"}:
        candidates = item.get(field, [])
        ordered = []
        for name in re.split(r"\s*;\s*|\s+\band\b\s+", value):
            options = [p for p in candidates if norm(name) in {norm(p.get("literal", "")),
                        norm(" ".join(p.get(k, "") for k in ("given", "non-dropping-particle", "family", "suffix"))),
                        norm(" ".join(p.get(k, "") for k in ("non-dropping-particle", "family", "given", "suffix")))}]
            if len(options) != 1 or options[0] in ordered:
                raise Problem("Text author or editor cannot be uniquely identified")
            ordered.append(options[0])
        return ordered
    return normalized(field, value, "json")


def apply_fields(root, library, cards, bindings, decisions, registry_status):
    card_index = {card["id"]: card for card in cards}
    pending = []
    for row in decisions:
        key = row.get("record")
        field = row.get("field")
        before, after = None, row.get("after")
        witnesses, attempted = [], None
        try:
            key = resolve(library, row["record"])
            item, field = library["items"][key], row["field"]
            before = item.get(field)
            if "before" not in row or before != row["before"] or not str(row.get("reason", "")).strip():
                raise Problem("Current field differs from before, or the decision needs a reason")
            after = row["after"]
            for selection in [row["select"], *row.get("corroborate", [])]:
                attempted = selection
                if isinstance(selection, str) or "source_key" in selection:
                    if isinstance(selection, str):
                        original, sep, selected_field = selection.rpartition("#")
                    else:
                        original, selected_field = selection["source_key"], selection["field"]
                    if selected_field != field or original not in library["raw"] or resolve(library, original) != key:
                        raise Problem("Library witness lacks the same version and field")
                    proof = field_witness(library["raw"], original, field)
                    if not proof["positions"]:
                        raise Problem("Selected library field has no original location")
                    value = proof["value"]
                elif "registry" in selection:
                    status = registry_status.get(key, {})
                    if not status.get("identity_matches") or selection["registry"] != status["file"] or field not in status["fields"]:
                        raise Problem("Registry witness is unresolved")
                    value = status["fields"][field]
                    proof = {"file": status["file"], "sha256": status["sha256"], "positions": status["positions"][field],
                             "field": field, "source_key": key, "value": value,
                             "uri": (status.get("receipt") or {}).get("url"),
                             "retrieved": (status.get("receipt") or {}).get("retrieved")}
                else:
                    card = card_index[selection["card"]]
                    binding = bindings.get(card["original"], {})
                    if binding.get("key") != key:
                        raise Problem("Selected original is not bound to the same publication version")
                    if card["kind"] not in {"record"} and binding["basis"] != "original-header-match":
                        raise Problem("Text field requires independent title and DOI checks at the original header")
                    proof = select(root, card, selection, field_evidence=True)
                    ids = {doi(x.group().rstrip(".")) for x in DOI.finditer(proof.get("context", ""))}
                    if ids and field != "DOI" and ids != {doi(item.get("DOI", ""))}:
                        raise Problem("DOI conflicts with target version")
                    value = observed(field, proof, item)
                proof = dict(proof, observed=value, normalized=value, field_role=field,
                             source_id=proof.get("source_id") or source_id(proof["file"],proof["sha256"]),
                             raw=proof.get("quote", [loc.get("raw") for loc in proof.get("positions", [])]),
                             rule="located-field-decoding" if "positions" in proof else "typed-original-extraction")
                witnesses.append(proof)
                if value != after or type(value) is not type(after):
                    raise Problem(f"Witness reads {value!r}, requested value is {after!r}")
            if field == "article-number" and item.get("type") == "article-journal" and item.get("number") not in (None, before, after):
                raise Problem("Journal number and article-number require an explicit role decision")
            changes = [field]
            if field == "article-number" and before is not None and item.get("number") == before and item.get("type") == "article-journal":
                changes.append("number")
            for changed in changes:
                decision = {
                    "record_id": key, "field": changed, "field_role":changed, "before": item.get(changed), "after": deepcopy(after),
                    "requested_after":deepcopy(after), "observed":[witness["observed"] for witness in witnesses],
                    "state":"applied",
                    "action": "verified" if item.get(changed) == after else "corrected",
                    "witnesses": deepcopy(witnesses), "reason": row["reason"]}
                library["field_decisions"][key][changed] = decision
                library["field_history"].append(deepcopy(decision))
                item[changed] = deepcopy(after)
        except (ValueError, KeyError, TypeError) as exc:
            library["field_history"].append({"record_id":key,"field_role":field,"before":before,"requested_after":after,
                    "after":before,"observed":[w["observed"] for w in witnesses],"witnesses":witnesses,
                    "state":"rejected","action":"conflict","selection":attempted,"reason":str(exc),
                    "declared_reason":row.get("reason")})
            pending.append({"status": "field-decision-rejected", "record": row.get("record"), "field": row.get("field"), "reason": str(exc)})
    return pending
