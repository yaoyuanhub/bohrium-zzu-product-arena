"""Case preparation, shared rendering, source replay and artifact verification."""
import difflib
from pathlib import Path
import re
import shutil

from common import Problem, dump, exact, inside, load, sha
from documents import Search, extract
from engine import compile_document, scopes, units
from field_evidence import apply_fields, binding_index, registry
from formatting import Style, catalog, output_key, verify_catalog
from identity import build
from library import doi, import_file
from native import FOOTNOTES, W, WORD_INLINE, Manuscript, SUPPORTED, preview
from provenance import evidence_index, source_index
from tex_structure import parse as parse_tex, segment_scope, selected_segments

LIB_SUFFIXES = {".bib", ".ris", ".enw", ".ref", ".tag"}
EXCLUDED = {"case.json", "task.md", "resources.yaml", "readme.md", "result.json", "decisions.json", "manifest.json"}
SOURCE_SUFFIXES = {".txt", ".md", ".pdf", ".xml", ".json", ".csv", ".tsv", ".docx", ".jats"}


def case_data(path):
    case = load(path)
    if not isinstance(case, dict) or "case_id" not in case:
        raise Problem("case.json needs its original case_id")
    return case


def listed_files(root):
    return [p.relative_to(root).as_posix() for p in sorted(root.rglob("*"))
            if p.is_file() and not p.is_symlink() and not any(x.startswith(".") for x in p.relative_to(root).parts)
            and p.name.casefold() not in EXCLUDED]


def own_path(root, value):
    if isinstance(value, dict):
        return value.get("file", value.get("path"))
    return value if isinstance(value, str) and inside(root, value).is_file() else None


def looks_library(root, name):
    path = inside(root, name)
    if path.suffix.lower() in LIB_SUFFIXES:
        return True
    if path.suffix.lower() == ".json":
        try:
            value = load(path)
            if isinstance(value, dict):
                value = value.get("message", value)
                if isinstance(value, dict):
                    value = value.get("items", value.get("references", value))
            entry = value[0] if isinstance(value, list) and value else value
            return isinstance(entry, dict) and "title" in entry and (
                "DOI" in entry or "author" in entry or "id" in entry or "issued" in entry)
        except (OSError, ValueError):
            return False
    if path.suffix.lower() == ".xml":
        with path.open("rb") as stream:
            return bool(re.search(rb"<(?:PubmedArticleSet|PubmedArticle|xml|records|record)(?:[>\s])", stream.read(6400)))
    return False


def inspect_case(case_path, mode="auto", draft=None, extra_sources=(), style=None):
    root = case_path.parent
    case = case_data(case_path)
    names = listed_files(root)
    lib_specs = case.get("libraries") or []
    if not lib_specs:
        lib_specs = [name for name in names if looks_library(root, name)]
    libraries = [dict({"ns": f"lib{index+1}"}, **(row if isinstance(row, dict) else {"file": row}))
                 for index, row in enumerate(lib_specs)]
    library_files = {row["file"] for row in libraries}
    explicitly = own_path(root, case.get("draft", case.get("manuscript")))
    if not explicitly:
        materials = case.get("materials") or case.get("inputs") or []
        if isinstance(materials, list):
            choices = [own_path(root, item) for item in materials if isinstance(item, dict) and str(item.get("role", "")).lower() in {"draft", "manuscript"}]
            explicitly = choices[0] if len(choices) == 1 else None
    draft_candidates = [name for name in names if Path(name).suffix.lower() in SUPPORTED and name not in library_files]
    probable = [name for name in draft_candidates if re.search(r"draft|manuscript|文章初稿|稿件|草稿|原稿", Path(name).stem, re.I)]
    draft = draft or explicitly or (probable[0] if len(probable) == 1 else None)
    source_config = case.get("sources") or {}
    bindings = {}
    sources = []
    if isinstance(source_config, dict):
        for key, value in source_config.items():
            if isinstance(value, str):
                name = value
                bindings[name] = key
            elif isinstance(value, dict):
                name = value.get("file", key)
                if value.get("record") or value.get("key"):
                    bindings[name] = value.get("record", value.get("key"))
            else:
                continue
            sources.append(name)
    else:
        sources.extend(own_path(root, row) for row in source_config)
    if mode == "catalog":
        draft = None
    if not draft and mode != "catalog" and len(draft_candidates) == 1 and not sources:
        name = draft_candidates[0]
        if Path(name).suffix.lower() in {".docx", ".tex"}:
            draft = name
    if mode == "auto":
        mode = "edit" if draft else "catalog" if libraries and not draft_candidates else "choose"
    sources.extend(name for name in names if name != draft and name not in library_files and Path(name).suffix.lower() in SOURCE_SUFFIXES)
    sources.extend(extra_sources)
    sources = list(dict.fromkeys(name for name in sources if name and name != draft))
    selected_style = style or case.get("style", "numeric")
    if isinstance(selected_style, str) and selected_style.casefold() in {"apa", "apa 7", "apa7", "gb/t 7714—2015", "gb/t 7714-2015", "gb2015"}:
        selected_style = "apa7" if selected_style.lower().startswith("apa") else "gb2015"
    plan = {"mode": mode, "draft": draft, "libraries": libraries, "sources": sources,
            "bindings": bindings, "style": selected_style, "bibliography": case.get("bibliography", {}),
            "bibliographies": case.get("bibliographies", {}), "contract_map": case.get("contract_map", {}),
            "contract_values": case.get("contract_values", {}), "status_map": case.get("status_map", {}),
            "relations": case.get("relations", []), "merges": case.get("merges", []),
            "tex_bibliography": case.get("tex_bibliography", {}),
            "observation_aliases": case.get("observation_aliases", {})}
    return {"case_id": case["case_id"], "draft_candidates": probable or draft_candidates,
            "files": names, "plan": plan, "output_contract": case.get("output_contract", {})}


def plan_files(plan):
    style = plan.get("style")
    style_file = style.get("csl") if isinstance(style, dict) else style if isinstance(style, str) and style.endswith(".csl") else None
    return set(name for name in [plan.get("draft"), style_file, *plan.get("sources", []),
                                 *[spec["file"] for spec in plan["libraries"]],
                                 *[s for s in plan.get("registry", [])]] if name)


def uses_csl(plan):
    style = plan.get("style","numeric")
    return isinstance(style,dict) and "csl" in style or isinstance(style,str) and style.lower().endswith(".csl")


def draft_units(manuscript, plan):
    if manuscript is None:
        return []
    tables = [scope["bib"] for scope in scopes(manuscript.text, plan, manuscript.protected).values()]
    from engine import overlap
    return [row for row in units(manuscript.text)
            if not overlap((row["start"], row["end"]), tables + manuscript.protected)]


def prepare(case_path, work, draft=None, mode="auto", style=None, sources=(), aliases=None,
            registries=(), check_doi=False, doi_limit=8):
    work.mkdir(parents=True, exist_ok=True)
    root = case_path.parent
    info = inspect_case(case_path, mode, draft, sources, style)
    plan = info["plan"]
    case = case_data(case_path)
    task = root / "task.md"
    restricted = case.get("allow_network") is False or case.get("allow_external_sources") is False
    if task.is_file():
        restricted = restricted or bool(re.search(r"仅(?:限|使用|依据)提供|禁止联网|不得使用外部|no external|only (?:the )?(?:provided|supplied) (?:sources|materials)|offline only", task.read_text(encoding="utf-8-sig"), re.I))
    if check_doi and restricted:
        raise Problem("The case limits evidence to its local materials")
    plan["registry"] = list(registries)
    plan["transcripts"] = []
    plan["grids"] = []
    plan["noncitations"] = []
    if aliases:
        plan["query_aliases"] = load(aliases)
    manuscript = Manuscript(inside(root, plan["draft"])) if plan["draft"] else None
    cards, source_notes = [], []
    for source in plan["sources"]:
        try:
            entries, notes = extract(root, source)
            cards.extend(entries)
            source_notes.extend(notes)
        except (OSError, ValueError) as exc:
            source_notes.append({"source": source, "status": "source-extraction-failed", "reason": str(exc)})
    library = build(root, plan["libraries"], plan["relations"], plan["merges"], cards)
    plan["registry_status"] = registry(root, work, library, registries, check_doi, doi_limit) if registries or check_doi else {}
    rows = draft_units(manuscript, plan)
    original_markers = compile_document(root, manuscript, plan, library, {}, {}, inspect_only=True) if manuscript else []
    search = Search(cards)
    for row in rows:
        query_aliases = plan.get("query_aliases", {})
        expanded = " ".join(str(v) for k, v in query_aliases.items() if k.casefold() in row["text"].casefold())
        row["candidate_cards"] = [c["id"] for c in search.rank([row["text"], expanded, f"{row['text']} {row['section']}"], 4)]
    files = {name: sha(inside(root, name)) for name in sorted(plan_files(plan))}
    if task.is_file():
        files["task.md"] = sha(task)
    files[case_path.name] = sha(case_path)
    initial = {"bindings": {}, "field_decisions": [], "old_labels": {}, "placements": [], "noncitations": [], "items": [],
               "relations": [], "merges": []}
    decisions = work / "decisions.json"
    if decisions.exists() and (work / "session.json").exists():
        old = load(work / "session.json")
        if old.get("files") != files or old.get("draft") != plan.get("draft"):
            if load(decisions) != initial:
                index = 1
                while (work / f"previous-decisions-{index}.json").exists():
                    index += 1
                shutil.copyfile(decisions, work / f"previous-decisions-{index}.json")
            dump(decisions, initial)
    else:
        dump(decisions, initial)
    dump(work / "session.json", {"case_id": info["case_id"], "files": files, "draft": plan["draft"], "units": rows,
                                "source_notes": source_notes, "draft_candidates": info["draft_candidates"],
                                "original_markers": original_markers})
    dump(work / "sources-index.json", source_index({**plan,"files":files},library,
                                                  binding_index(cards,library,plan["bindings"])[0],plan["registry_status"]))
    dump(work / "plan-base.json", plan)
    dump(work / "cards.json", cards)
    dump(work / "fields-index.json", library)
    bindings, _ = binding_index(cards, library, plan["bindings"])
    field_review = []
    for source, binding in bindings.items():
        target = library["items"][binding["key"]]
        for card in [c for c in cards if c["original"] == source and c["page"] in (None, 1)][:10]:
            for m in re.finditer(r"(?i)\b(Volume|Vol\.?|Issue|Article number)\s*[:=]?\s*([A-Za-z]*\d+(?:[-–]\d+)?)", card["quote"]):
                field = {"volume": "volume", "vol": "volume", "issue": "issue", "article number": "article-number"}[m.group(1).lower().rstrip(".")]
                if target.get(field) != m.group(2):
                    field_review.append({"record": target["id"], "field": field, "current": target.get(field),
                                         "candidate": m.group(2), "card": card["id"], "quote": m.group()})
    dump(work / "field-review.json", field_review)
    lines = ["# Citation review", f"Case {info['case_id']} · {plan['mode']}", "",
             "Read the case contract and original materials. Select evidence and record decisions in decisions.json.", ""]
    if plan["mode"] == "choose":
        lines.extend(["Select the manuscript with --draft or explicitly choose --mode catalog.", *info["draft_candidates"], ""])
    if field_review:
        lines.extend(["## Field candidates", *[f"- {r['record']} {r['field']} {r['current']} → {r['candidate']} ({r['card']})" for r in field_review[:8]], ""])
    lines.extend(["## Draft units", *[f"- {r['id']} (line {r['line']}) {r['text'][:180]} · {', '.join(r['candidate_cards']) or 'no match'}" for r in rows[:22]]])
    (work / "review.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    extraction_dir = work / "extracted"
    extraction_dir.mkdir(exist_ok=True)
    for index, source in enumerate(plan["sources"], 1):
        subset = [c for c in cards if c["original"] == source]
        (extraction_dir / f"source-{index}.txt").write_text("\n\n".join(
            f"{c['id']} [page {c['page'] or '-'}] {c['quote']}" for c in subset), encoding="utf-8")
    return info


def reviewed_plan(case_path, work):
    root = case_path.parent
    session = load(work / "session.json")
    for name, fingerprint in session["files"].items():
        if sha(inside(root, name)) != fingerprint:
            raise Problem(f"Input changed since prepare: {name}")
    plan = load(work / "plan-base.json")
    decisions = load(work / "decisions.json")
    plan["bindings"].update(decisions.get("bindings", {}))
    for key in ("relations", "merges"):
        plan[key] = [*plan.get(key, []), *decisions.get(key, [])]
    for key in ("field_decisions", "placements", "old_labels", "noncitations", "contract_map", "contract_values", "status_map", "attachments"):
        if key in decisions:
            defaults = plan.get(key)
            plan[key] = {**defaults, **decisions[key]} if isinstance(defaults, dict) else decisions[key]
    plan["edits"], coverage, pending = [], {}, []
    if plan["mode"] == "choose":
        raise Problem("Select an actual draft or catalog mode before finish")
    unit_by_id = {row["id"]: row for row in session["units"]}
    for decision in decisions.get("items", []):
        unit = unit_by_id.get(decision.get("unit"))
        if unit is None:
            pending.append({"status": "unexpected-unit", "unit": decision.get("unit")})
            continue
        action = decision.get("action")
        reason = decision.get("reason", "")
        if action not in {"cite", "keep", "uncertain", "contradicted", "edit"} or not reason.strip():
            pending.append({"status": "invalid-unit-decision", "unit": unit["id"]})
            continue
        old = decision.get("old", unit["text"])
        try:
            local_start, local_end = exact(unit["text"], old, decision.get("unit_location"))
        except ValueError as exc:
            pending.append({"status": "invalid-unit-anchor", "unit": unit["id"], "reason": str(exc)})
            continue
        coverage.setdefault(unit["id"],[]).append((local_start,local_end))
        if action in {"uncertain", "contradicted"}:
            pending.append({"status": action, "unit": unit["id"], "line": unit["line"], "text": old, "reason": reason})
        if action == "keep":
            if unit["priority"] == "high" and not unit["markers"] and re.search(r"\d+(?:\.\d+)?\s*%|study found|研究表明", old, re.I) and not decision.get("author_provided"):
                pending.append({"status": "claim-review", "unit": unit["id"], "text": old, "reason": reason})
            continue
        if action == "cite" or "new" in decision:
            plan["edits"].append(dict(decision, old=old, new=decision.get("new", old),
                                      location={"start": unit["start"]+local_start}))
    for placement in plan.get("placements", []):
        draft = Manuscript(inside(root, plan["draft"])).text if plan.get("draft") else ""
        try:
            start, end = exact(draft, placement["quote"], placement.get("location", placement))
            for u in session["units"]:
                if (start,end) == (u["start"],u["end"]):
                    coverage.setdefault(u["id"],[]).append((0,len(u["text"])))
        except ValueError:
            pass
    for unit in session["units"]:
        spans = coverage.get(unit["id"],[])
        cursor, chunks = 0,[]
        for start,end in sorted(spans):
            if start>cursor:
                chunks.append(unit["text"][cursor:start])
            cursor = max(cursor,end)
        chunks.append(unit["text"][cursor:])
        remainder = " ".join(text.strip(" \t\n,.!?;:，。；：！？") for text in chunks).strip()
        if remainder:
            pending.append({"status":"unreviewed-remainder" if spans else "unreviewed-unit",
                            "unit":unit["id"],"line":unit["line"],"text":remainder})
    plan["coverage_pending"] = pending
    plan["source_notes"] = session["source_notes"]
    plan["files"] = session["files"]
    return plan


def normalize_plan(plan):
    plan = dict(plan)
    plan["libraries"] = [dict({"ns": f"lib{i+1}"}, **(entry if isinstance(entry, dict) else {"file": entry}))
                         for i, entry in enumerate(plan.get("libraries", []))]
    source_config = plan.get("sources", [])
    plan["bindings"] = dict(plan.get("bindings", {}))
    if isinstance(source_config, dict):
        sources = []
        for key, value in source_config.items():
            for spec in value if isinstance(value, list) else [value]:
                if isinstance(spec, dict):
                    name, record = spec.get("file", key), spec.get("record", spec.get("key", key))
                else:
                    name, record = spec, key
                sources.append(name)
                plan["bindings"][name] = record
        plan["sources"] = list(dict.fromkeys(sources))
    else:
        plan["sources"] = source_config
    plan.setdefault("mode", "edit" if plan.get("draft") else "catalog")
    terms = plan.setdefault("observation_aliases", {})
    if not isinstance(terms, dict) or any(not isinstance(role,str) or not isinstance(aliases,dict) or any(
            not isinstance(key,str) or not isinstance(value,str) or not key.strip() or not value.strip()
            for key,value in aliases.items()) for role,aliases in terms.items()):
        raise Problem("observation_aliases maps roles to confirmed literal aliases and values")
    for key in ("relations", "merges"):
        plan.setdefault(key, [])
        if not isinstance(plan[key], list):
            raise Problem(f"{key} must contain a list of publication decisions")
    return plan


def read_cards(root, plan):
    results, issues = [], []
    for name in plan["sources"]:
        try:
            items, notes = extract(root, name, plan.get("transcripts"), plan.get("grids"))
            results.extend(items)
            issues.extend(notes)
        except (OSError, ValueError) as exc:
            issues.append({"source": name, "status": "source-extraction-failed", "reason": str(exc)})
    return results, issues


def save_review(out, rendered, library, pending):
    lines = ["# Author review", "", "## Changes", ""]
    for row in rendered.get("changes", []):
        lines.extend([f"- Offset {row['start']} · {row['reason']}", f"  - Before {row['old']}", f"  - After {row['new']}"])
    lines.extend(["", "## Citation evidence", ""])
    for row in rendered.get("citations", []):
        for link in row["links"]:
            lines.append(f"- {row['marker']} · {library['items'][link['record']].get('title', link['record'])} · {link['basis']} · {link['why']}")
            if link.get("claim_text"):
                lines.append(f"  - Supported text {link['claim_text'].strip()}")
            for p in link.get("proofs", []):
                lines.append(f"  - {p['file']} · physical page {p.get('page') or '—'} · {p.get('locator') or p.get('cell') or ''} · {p.get('quote', p.get('value', ''))}")
    if library["publication_review"]:
        lines.extend(["", "## Publication relationships", ""])
        for row in library["publication_review"]:
            lines.append(f"- {row['keep']} / {row['other']} · {row['decision']} · {row['status']} · {row['reason']}")
            for proof in row.get("proof", []):
                lines.append(f"  - {proof['file']} · {proof.get('quote', proof.get('value', ''))}")
    lines.extend(["", "## Field decisions", ""])
    for fields in library["field_decisions"].values():
        for row in fields.values():
            if row["action"] in {"corrected", "verified"}:
                lines.append(f"- {row['record_id']} · {row['field']} · {row['before']} → {row['after']} · {row['reason']}")
    lines.extend(["", "## Open review items", ""])
    for row in pending:
        lines.append("- " + " · ".join(str(value) for value in row.values()))
    (out / "author-review.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def native_check(target, rendered, tex_settings=None):
    if target.suffix == ".tex":
        data = target.read_text(encoding="utf-8")
        info = parse_tex(data)
        independent = selected_segments(info, tex_settings)
        def scope(row):
            segment = segment_scope(row)
            return segment if segment in independent else row["scope"]

        found = [(scope(row), row["keys"]) for row in info["citations"] if row["command"] != "nocite"]
        expected = [(row["scope"], [output_key(key) for key in row["keys"]])
                    for row in sorted(rendered["citations"], key=lambda item: item["final_start"])]
        if found != expected and not rendered["held_scopes"]:
            raise Problem("TeX citation keys or owning sections disagree with the reviewed edits")
        native_citations = [row for row in info["citations"] if row["command"] != "nocite"]
        if found == expected:
            ordered = sorted(rendered["citations"], key=lambda item: item["final_start"])
            for row, native in zip(ordered, native_citations):
                row["native_location"] = {"start": native["start"], "end": native["end"], "scope": scope(native)}
        if info["biblatex"] and expected:
            resources = info["resources"]
            if len(resources) != 1 or resources[0]["file"] != "references.bib":
                raise Problem("TeX must reference one synchronized bibliography database")
            entries = import_file(target.parent, {"ns": "generated", "file": "references.bib", "format": "bibtex"})
            actual = {row["origin"]["original_key"] for row in entries.values()}
            requested = {key for row in info["citations"] for key in row["keys"] if key != "*"}
            if not requested <= actual:
                raise Problem("TeX bibliography is missing an actual cited key")
            printed = {scope(row) for row in info["prints"]}
            if not {scope for scope, _ in found} <= printed:
                raise Problem("A cited BibLaTeX section has no matching printbibliography")
        elif expected:
            keys = re.findall(r"\\bibitem(?:\[[^\]]*\])?\{([^{}]+)\}", data)
            if len(keys) != len(set(keys)) or not {key for _, names in expected for key in names} <= set(keys):
                raise Problem("Traditional TeX bibliography has a duplicate or missing citation key")
        return info
    reopened = Manuscript(target)
    if reopened.kind in {".jats", ".xml"}:
        actual = [("".join(e.itertext()), e.get("rid", "").split()) for e in reopened.parts["jats"].iter()
                  if e.tag.rsplit("}", 1)[-1] == "xref" and e.get("ref-type") == "bibr"]
        expected = [(row["marker"], [output_key(key) for key in row["keys"]])
                    for row in sorted(rendered["citations"], key=lambda r: (r["final_start"], r["id"]))]
        if not rendered["held_scopes"] and actual != expected:
            raise Problem("JATS bibr markers failed read-back")
    elif reopened.kind == ".docx":
        notes = rendered.get("native_notes", {})
        referenced = []
        if notes:
            footnotes = reopened.parts.get(FOOTNOTES)
            if footnotes is None:
                raise Problem("Native Word footnotes part is missing")
            ids = [n.get(W+"id") for n in footnotes]
            if len(ids) != len(set(ids)):
                raise Problem("Word footnote IDs are duplicated after writing")
            actual = {n.get(W+"id"): "".join(t.text or "" for t in n.iter(W+"t")).strip()
                      for n in footnotes if n.get(W+"type") is None}
            if len(actual) < len(notes):
                raise Problem("Native Word footnote definitions are missing")
            newest = sorted(actual, key=int)[-len(notes):]
            fields = [element.get(W+"id") for part, tree in reopened.parts.items() if part != FOOTNOTES
                      for element in tree.iter(W+"footnoteReference")]
            for ident, (marker, text) in zip(newest, notes.items()):
                if actual[ident] != text or fields.count(ident) != 1:
                    raise Problem("Native Word footnote call does not match its bibliography definition")
                referenced.append({"id": ident, "marker": marker, "text": text})
            if not set(fields) <= set(ids):
                raise Problem("Native Word footnote call has a missing target")
        for row in rendered["citations"]:
            if row["marker"] in notes:
                continue
            marker = WORD_INLINE.sub(lambda m: re.sub(r"(?:^<[^>]+>|</[^>]+>$|^\*+|\*+$)", "", m[0]), row["marker"])
            if marker not in reopened.text:
                raise Problem(f"Missing in native Word read-back: {marker}")
        return {"kind": "docx", "footnotes": referenced} if referenced else {"kind": "docx"}
    elif reopened.text != rendered["revised"]:
        raise Problem("Written manuscript differs from compiled final text")


def materialize(case, root, out, plan, receipt_root=None, replay=False):
    plan = normalize_plan(plan)
    cards, source_notes = read_cards(root, plan)
    library = build(root, plan["libraries"], plan["relations"], plan["merges"], cards)
    registry_status = dict(plan.get("registry_status", {}))
    if plan.get("registry"):
        registry_status.update(registry(root, out, library, plan["registry"]))
    for key, receipt in registry_status.items():
        if receipt.get("receipt"):
            if receipt_root is None:
                raise Problem("Missing registry receipt directory")
            path = inside(receipt_root, receipt["file"])
            if sha(path) != receipt["sha256"] or sha(path) != receipt["receipt"]["sha256"]:
                raise Problem("Recorded registry receipt changed")
            original_record = import_file(path.parent, {"ns": "receipt", "file": path.name, "format": "json"})
            if receipt.get("identity_matches"):
                source_value = next(iter(original_record.values()))["item"]
                source_value.pop("id")
                if source_value != receipt["fields"]:
                    raise Problem("Registry response does not reproduce saved fields")
    bindings, binding_pending = binding_index(cards, library, plan["bindings"])
    for source, binding in bindings.items():
        if binding["basis"] == "original-header-match":
            registry_status.setdefault(binding["key"], {"status": "original-header-match", "file": source})
    for key in library["items"]:
        registry_status.setdefault(key, {"status": "library-only"})
    identifiers = [doi(item.get("DOI", "")) for item in library["items"].values()]
    for key, item in library["items"].items():
        identifier = doi(item.get("DOI", ""))
        row = registry_status[key]
        if identifier and identifiers.count(identifier) > 1 and row.get("identity_matches"):
            row.update(status="ambiguous-registry-edition", identity_matches=False,
                       reason="One DOI registry response cannot distinguish the retained publication editions")
    pending = [*library["conflicts"], *binding_pending, *plan.get("coverage_pending", []), *source_notes]
    pending.extend(apply_fields(root, library, cards, bindings, plan.get("field_decisions", []), registry_status))
    pending.extend({"record": key, **row} for key, row in registry_status.items() if row.get("status") in {
        "metadata-conflict", "identifier-review", "lookup-unconfirmed", "lookup-deferred", "ambiguous-registry-edition"})
    rendered = {"changes": [], "citations": [], "held_scopes": [], "numbers": {}}
    revised_name, preview_name, failure, native_structure = None, None, False, None
    manuscript = None
    csl_missing = uses_csl(plan) and plan.get("csl_backend_available") is False
    if csl_missing:
        if plan.get("draft") and plan["mode"] != "catalog":
            source = inside(root,plan["draft"])
            revised_name = "original"+source.suffix
            shutil.copyfile(source,out/revised_name)
        pending.append({"status":"csl-backend-unavailable","reason":"Pandoc citeproc was unavailable. The supplied manuscript and CSL JSON are preserved for review."})
        refs = "## Bibliography inventory awaiting the specified CSL\n\n" + "\n".join(
                f"- {key} · {item.get('title',key)}" for key,item in library["items"].items()) + "\n"
    elif plan.get("draft") and plan["mode"] != "catalog":
        manuscript = Manuscript(inside(root, plan["draft"]))
        rendered = compile_document(root, manuscript, plan, library, {c["id"]: c for c in cards}, bindings)
        pending.extend(rendered["pending"])
        suffix = manuscript.kind
        revised_name = "revised" + suffix
        try:
            if suffix in {".jats", ".xml"} and rendered["held_scopes"] and len(rendered["numbers"]):
                raise Problem("Multiple independent JATS reference lists require manual write-back")
            if suffix == ".tex" and rendered["citations"] and rendered["held_scopes"]:
                raise Problem("Cannot safely change a native bibliography with unresolved original references")
            target = out / revised_name
            manuscript.write(target, rendered["revised"], rendered["native_entries"], rendered["citations"],
                             plan.get("style"), library["items"], rebuild_jats=not rendered["held_scopes"],
                             tex_settings=plan.get("tex_bibliography"), native_notes=rendered.get("native_notes"))
            if suffix == ".tex":
                pending.extend(catalog(out, list(library["items"].values())))
            native_structure = native_check(target, rendered, plan.get("tex_bibliography"))
        except (OSError, ValueError) as exc:
            target = out / revised_name
            target.unlink(missing_ok=True)
            shutil.copyfile(manuscript.file, out / ("original" + suffix))
            revised_name = "proposed-revision.md"
            (out / revised_name).write_text(rendered["revised"], encoding="utf-8")
            pending.append({"status": "native-write-failed", "reason": str(exc)})
            failure = True
        diff = difflib.unified_diff(manuscript.text.splitlines(keepends=True), rendered["revised"].splitlines(keepends=True),
                                    fromfile=plan["draft"], tofile=revised_name)
        (out / "changes.diff").write_text("".join(diff), encoding="utf-8")
        refs = rendered["references"]
    else:
        if not library["items"]:
            raise Problem("No actual library or editable draft selected")
        keys = list(library["items"])
        style = Style(root, plan.get("style", "numeric"), keys, library["items"])
        if style.name == "csl":
            style.render_csl([])
        numbers = {key:i for i,key in enumerate(style.order,1)}
        lines = style.entries(numbers)
        refs = "## References\n\n" + "\n\n".join(lines) + "\n"
        rendered["numbers"] = {"main":numbers}
        rendered["bibliography_entries"] = [("main",key,line) for key,line in zip(style.order,lines)]
        if style.name == "gb2015":
            from formatting import TAGS
            pending.extend({"status": "style-review", "record": key} for key in keys if library["items"][key].get("type") not in TAGS)
    if plan["mode"] == "catalog" or plan.get("style") in ("pandoc", "latex") and not (out/"references.bib").exists():
        pending.extend(catalog(out, list(library["items"].values())))
    (out / "references.md").write_text(refs, encoding="utf-8")
    if revised_name and not failure and not replay and not csl_missing:
        rendered_pdf, issue = preview(out / revised_name)
        if issue:
            pending.append({"status": "preview-review", "reason": issue})
        if rendered_pdf:
            preview_name = rendered_pdf.name
    dump(out / "library.json", list(library["items"].values()))
    dump(out / "field-evidence.json", library["field_decisions"])
    evidence = evidence_index(plan, library, bindings, registry_status, rendered, manuscript,
                              (out/"references.md").read_text(encoding="utf-8"))
    dump(out/"evidence-index.json",evidence)
    save_review(out, rendered, library, pending)
    artifacts = {"references": "references.md", "library": "library.json", "field_evidence": "field-evidence.json",
                 "author_review": "author-review.md", "ledger": "ledger.json", "evidence_index":"evidence-index.json"}
    for path in ("references.ris", "references.bib", "changes.diff"):
        if (out / path).is_file():
            artifacts[path.replace(".", "_")] = path
    if revised_name:
        artifacts["revised"] = revised_name
    if preview_name:
        artifacts["preview"] = preview_name
    for role, name in (("render_log", "render.log"), ("tex_compiler_log", "revised.log"),
                       ("biber_sections", "revised.bbl"), ("biber_log", "revised.blg")):
        if (out / name).is_file():
            artifacts[role] = name
    for row in plan.get("attachments", []):
        if not row.get("reason") or not row.get("role"):
            raise Problem("Attachment requires a real file, role and reason")
        name = "attachment-" + Path(row.get("name", row["file"])).name
        if row["role"] in artifacts or (out / name).exists():
            raise Problem("Attachment role or target conflicts with actual output")
        shutil.copyfile(inside(root, row["file"]), inside(out, name))
        artifacts[row["role"]] = name
    status = "failed" if failure else "partial" if pending else "complete"
    main = revised_name or "references.md"
    ledger = {"case_id": case["case_id"], "status": status, "input_fingerprints": plan.get("files", {}),
              "identity_decisions": library["decisions"], "aliases": library["aliases"], "bindings": bindings,
              "publication_review": library["publication_review"], "identity_candidates": library["identity_candidates"],
              "original_markers": rendered.get("original_markers", []),
              "registry": registry_status, "field_decisions": library["field_decisions"], "origins": {k: v["origin"] for k, v in library["raw"].items()},
              "citations": rendered["citations"], "changes": rendered["changes"], "scopes": rendered["numbers"],
              "field_history":library["field_history"],"evidence_counts":evidence["counts"],
              "held_scopes": rendered["held_scopes"], "pending": pending, "artifacts": artifacts,
              "attachments": plan.get("attachments", []), "main": main, "native_structure": native_structure}
    facts = {"case_id": case["case_id"], "status": status, "main_result": main, "revised": revised_name,
             "artifacts": artifacts, "sources": rendered["citations"], "uncertainty": pending,
             "changes": rendered["changes"], "verified": not failure, "ready_for_delivery": status == "complete"}
    return ledger, facts
