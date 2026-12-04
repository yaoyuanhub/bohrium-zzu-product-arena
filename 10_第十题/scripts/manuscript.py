"""Read original documents, locate evidence, and check the actual edited manuscript."""
import argparse
from collections import Counter, defaultdict
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile

import pdf_witness
from check_facts import input_inventory
from table_cells import csv_records
from tex_source import CITES, Review, commands, dump, load, normalized, read, sha, tree, within, ws


TEXT_TYPES = {".tex", ".ltx", ".md", ".txt", ".bib", ".csv", ".tsv", ".yaml", ".yml", ".json"}
SUPPORTED = TEXT_TYPES | {".pdf", ".docx"}
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def word_text(node):
    return "".join(el.text or "" if el.tag == W+"t" else "\t" if el.tag == W+"tab"
                   else "\n" if el.tag in (W+"br", W+"cr") else ""
                   for el in node.iter())


def docx_segments(path, limitations):
    with ZipFile(path) as doc:
        document = ET.fromstring(doc.read("word/document.xml"))
        companion = any(name.startswith(("word/header", "word/footer")) for name in doc.namelist())
    if companion or any(el.tag.split("}")[-1] in {"txbxContent", "ins", "del", "oMath"} for el in document.iter()):
        limitations.append("Open the actual Word rendering for headers, formulas, text boxes or tracked revisions.")
    body = document.find(W+"body")
    p_no, t_no = 0, 0
    for child in body:
        if child.tag == W+"p":
            p_no += 1
            text = word_text(child)
            if text.strip():
                yield {"locator": f"p{p_no}", "paragraph": p_no, "text": text}
        elif child.tag == W+"tbl":
            t_no += 1
            if child.findall(f".//{W}tc/{W}tbl"):
                limitations.append(f"Table {t_no}: nested cells require visual review.")
            vertical = {}
            for r_no, row in enumerate(child.findall(W+"tr"), 1):
                before = row.find(f"{W}trPr/{W}gridBefore")
                column = 1 + (int(before.attrib.get(W+"val", 0)) if before is not None else 0)
                following = {}
                for cell in row.findall(W+"tc"):
                    span = cell.find(f"{W}tcPr/{W}gridSpan")
                    count = int(span.attrib.get(W+"val", 1)) if span is not None else 1
                    merge = cell.find(f"{W}tcPr/{W}vMerge")
                    merge_state, origin = None, None
                    if merge is not None:
                        merge_state = merge.attrib.get(W+"val", "continue")
                        origin = r_no if merge_state == "restart" else vertical.get(column)
                        if origin is None:
                            limitations.append(f"Table {t_no} row {r_no} column {column}: ambiguous vertical merge.")
                        for physical in range(column, column + count):
                            following[physical] = origin
                    text = "\n".join(word_text(p) for p in cell.findall(W+"p"))
                    yield {"locator": f"t{t_no}r{r_no}c{column}", "table": t_no, "row": r_no,
                           "column": column, "column_span": count, "vertical_merge": merge_state,
                           "merge_start_row": origin, "text": text}
                    column += count
                vertical = following


def extract(path, identity=None, pages=None, selection=None):
    name = identity or path.name
    suffix = path.suffix.lower()
    selection = selection or {}
    if suffix == ".pdf":
        # Reuse the original extraction mode when locating the same scientific passage.
        with TemporaryDirectory(prefix="tex-evidence-pdf-") as scratch:
            use_ocr = bool(selection.get("ocr"))
            result = pdf_witness.extract(path, pages=pages or selection.get("pages"), identity=name,
                                         characters=bool(selection.get("characters")), ocr=use_ocr,
                                         language=selection.get("language", "eng"),
                                         render=Path(scratch) if use_ocr else None,
                                         parser=selection.get("parser"))
            if use_ocr:
                result["previews"] = []
                for row in result["ocr_runs"]:
                    for field in ("image", "tsv", "stderr"):
                        row.pop(field, None)
            return result
    if suffix not in SUPPORTED:
        raise ValueError(f"Unsupported evidence format: {suffix}")
    if pages:
        raise ValueError("Physical page selection requires a PDF source")
    fingerprint = sha(path)
    source_id = f"{name}@{fingerprint}"
    limitations = []
    if suffix == ".docx":
        parser = "docx-xml"
        parts = list(docx_segments(path, limitations))
        mode = "body_paragraphs_and_cells"
    elif suffix in {".csv", ".tsv"}:
        parser = "python-csv"
        mode = "records"
        parts = [{"locator": f"r{i}", "record": i, "line": row["line"], "end_line": row["end_line"],
                  "cells": [{"column": column, "text": val} for column, val in enumerate(row["cells"], 1)],
                  "text": " | ".join(row["cells"])}
                 for i, row in enumerate(csv_records(read(path), "\t" if suffix == ".tsv" else ","), 1)]
    else:
        parser = "utf-8"
        mode = "paragraphs"
        parts, paragraph, start = [], [], 1
        for index, line in enumerate([*read(path).splitlines(), ""], 1):
            if line.strip():
                if not paragraph:
                    start = index
                paragraph.append(line)
            elif paragraph:
                parts.append({"locator": f"l{start}-{index-1}", "line": start, "end_line": index - 1,
                              "text": "\n".join(paragraph)})
                paragraph.clear()
    return {"source_id": source_id, "path": name, "sha256": fingerprint, "parser": parser, "mode": mode,
            "segments": [dict(s, segment_id=f"{source_id}:{s['locator']}") for s in parts],
            "geometry_available": False, "limitations": limitations,
            "status": "review" if limitations else "checked"}


class Locator:
    def __init__(self, root):
        self.root = root
        self.records = {}

    def documents(self, specs):
        for file in specs:
            yield self.document(file)

    def document(self, file, selection=None):
        selection = selection or {}
        key = (file, tuple(sorted(selection.items())))
        if key not in self.records:
            self.records[key] = extract(within(self.root, file), file, selection=selection)
        return self.records[key]

    def matches(self, spec, paths=None):
        quote = ws(spec["quote"])
        if not quote:
            raise ValueError("Evidence quote must be nonempty")
        docs = [spec["file"]] if "file" in spec else paths
        if not docs:
            raise Review("No source file specified for quote")
        results = []
        for file in docs:
            options = dict(spec.get("extraction", {}))
            if "page" in spec:
                if type(spec["page"]) is not int or spec["page"] < 1:
                    raise ValueError("Evidence page must be a positive physical page number")
                options["pages"] = str(spec["page"])
            data = self.document(file, options)
            fingerprint = spec.get("source_sha256", spec.get("sha256"))
            if fingerprint and fingerprint != data["sha256"]:
                raise Review(f"Source fingerprint changed: {file}")
            if spec.get("parser_version") and spec["parser_version"] != data.get("parser_version"):
                raise Review(f"Recorded parser version differs for {file}")
            if options.get("ocr") and any(p.get("needs_reading") for p in data.get("pages", [])):
                raise Review(f"Recorded OCR could not be repeated for {file}; read the rendered source page")
            segments = data["segments"]
            if "segment_id" in spec:
                segments = [s for s in segments if s["segment_id"] == spec["segment_id"]]
            for index, item in enumerate(segments):
                text = ws(item["text"])
                sequence = [item]
                if item.get("page") and quote not in text and len(quote) > 2:
                    words = quote.split()
                    for size in range(min(len(words) - 1, len(text.split())), 0, -1):
                        prefix = " ".join(words[:size])
                        if text.endswith(prefix):
                            for upcoming in segments[index + 1:index + 5]:
                                if upcoming.get("page") != item.get("page"):
                                    break
                                sequence.append(upcoming)
                                text += " " + ws(upcoming["text"])
                                if quote in text:
                                    break
                            break
                for hit in re.finditer(re.escape(quote), text):
                    if hit.start() >= len(ws(item["text"])):
                        continue
                    position = {k: item[k] for k in ("page", "line", "end_line", "paragraph",
                                                     "table", "row", "column", "bbox") if k in item}
                    if item.get("line") is not None and len(sequence) == 1:
                        raw_lines = item["text"].splitlines() or [item["text"]]
                        offsets = [len(ws(" ".join(raw_lines[:i]))) for i in range(len(raw_lines))]
                        position["quote_line"] = item["line"] + max(i for i, n in enumerate(offsets) if n <= hit.start())
                    results.append(dict(position, file=file, sha256=data["sha256"], short_quote=quote,
                                        source_id=data["source_id"], segment_id=item["segment_id"],
                                        segment_ids=[s["segment_id"] for s in sequence], parser=data["parser"],
                                        mode=data["mode"], text=text))
        return results

    def unique(self, spec, paths=None):
        matches = self.matches(spec, paths)
        if len(matches) != 1:
            raise Review(f"Quote needs one location, found {len(matches)}: {spec['quote']!r}")
        return matches[0]


def terms(query):
    return set(re.findall(r"[\w][\w.-]+|[\u3400-\u9fff]", normalized(query)))


def questions(draft, task, queries, budget):
    result = list(queries)
    if task:
        result.extend(ws(line) for line in read(task).splitlines() if len(ws(line)) >= 10)
    if draft and len(result) < budget:
        files = tree(draft) if draft.is_dir() else [draft]
        for path in files:
            if path.suffix.lower() not in {".tex", ".ltx", ".md", ".txt"}:
                continue
            for line in read(path).splitlines():
                if len(ws(line)) >= 12 and re.search(r"\d|\\(?:ref|cite)|[图表式]", line):
                    result.append(ws(line)[:220])
                if len(result) >= budget:
                    break
            if len(result) >= budget:
                break
    return list(dict.fromkeys(result))[:budget]


def discover(args):
    source = args.sources.resolve(strict=True)
    root = source if source.is_dir() else source.parent
    queries = questions(args.draft, args.task, args.query, args.budget)
    if not queries:
        raise ValueError("Provide a query, task description or draft with evidence questions")
    locate = Locator(root)
    hits, errors, hashes = [], [], {}
    for file in tree(root) if source.is_dir() else [source]:
        if file.suffix.lower() not in SUPPORTED:
            continue
        if not args.include_brief and (file.name in {"task.md", "case.json", "resources.yaml"}
                                       or args.task and file == args.task.resolve()):
            continue
        relative = file.relative_to(root).as_posix()
        try:
            record = locate.document(relative)
            hashes[relative] = record["sha256"]
            segments = record["segments"]
            for index, segment in enumerate(segments):
                if segment.get("margin_candidate") or not ws(segment["text"]):
                    continue
                context = [s["text"] for s in segments[max(0, index-1):index+2]
                           if s.get("page") == segment.get("page")]
                hits.append((relative, segment, context, terms(segment["text"])))
            errors.extend({"file": relative, "reason": reason} for reason in record["limitations"])
        except (OSError, ValueError, RuntimeError, BadZipFile, ET.ParseError) as exc:
            errors.append({"file": relative, "reason": str(exc)})
    responses = []
    for query in queries:
        keys = terms(query)
        relevant = [(len(keys & words) + 4 * (normalized(query) in normalized(segment["text"])),
                     file, segment, context) for file, segment, context, words in hits if keys & words]
        relevant.sort(key=lambda row: -row[0])
        candidates, seen = [], set()
        for distinct in (True, False):
            for score, file, segment, context in relevant:
                bucket = (file, segment.get("page"))
                if (distinct and bucket in seen) or any(c["segment_id"] == segment["segment_id"] for c in candidates):
                    continue
                item = {key: value for key, value in segment.items() if key not in ("words", "text")}
                candidates.append(dict(item, file=file, sha256=hashes[file], score=score,
                                       quote=ws(segment["text"])[:450], context=[ws(c)[:450] for c in context]))
                seen.add(bucket)
                if len(candidates) >= args.limit:
                    break
            if len(candidates) >= args.limit:
                break
        responses.append({"question": query, "candidates": candidates})
    return {"status": "review" if errors or any(not item["candidates"] for item in responses) else "checked",
            "questions": responses, "source_files": hashes, "read_issues": errors,
            "note": "Candidates locate potentially relevant source text. Read the actual source to decide support."}


def verify(args):
    source, draft = args.sources.resolve(strict=True), args.draft.resolve(strict=True)
    originals, targets = Locator(source), Locator(draft)
    stale_paths = [p.relative_to(draft).as_posix() for p in tree(draft) if p.suffix.lower() in {".tex", ".ltx"}]
    items, errors, manual = [], [], []
    ids = set()
    for entry in load(args.decisions):
        identifier, state = entry["id"], entry["state"]
        if identifier in ids or state not in {"open", "bounded", "resolved"}:
            raise ValueError(f"Invalid/repeated decision {identifier!r}")
        ids.add(identifier)
        if not ws(entry["issue"]) or not ws(entry["decision"]):
            raise ValueError(f"Decision {identifier}: issue and decision required")
        if state in {"open", "bounded"} and not ws(entry.get("limit", "")):
            raise ValueError(f"Decision {identifier}: give a specific limitation")
        row = {"id": identifier, "state": state, "issue": entry["issue"], "decision": entry["decision"],
               "evidence": [], "targets": [], "stale": [], "limits": entry.get("limit")}
        if state == "open":
            manual.append(f"{identifier}: {entry['limit']}")
        if state != "open" and (not entry["evidence"] or not entry["targets"]):
            errors.append(f"{identifier}: need actual source and target positions")
        for key, locator in (("evidence", originals), ("targets", targets)):
            for spec in entry[key]:
                if key == "evidence" and spec["role"] not in {"supports", "qualifies", "contradicts"}:
                    raise ValueError("Unknown evidence relation")
                try:
                    row[key].append(dict(locator.unique(spec), role=spec.get("role")))
                except Review as exc:
                    manual.append(f"{identifier} {key}: {exc}")
        for spec in entry.get("stale", []):
            matches = targets.matches(spec, stale_paths)
            row["stale"].extend(matches)
            if matches:
                errors.append(f"{identifier}: superseded wording remains in actual manuscript")
        items.append(row)
    if not ids:
        raise ValueError("Decision report requires at least one decision")
    target_hashes = {record["path"]: record["sha256"] for record in targets.records.values()}
    return {"status": "review" if errors or manual else "checked", "decisions": items,
            "source_files": input_inventory(source), "target_files": target_hashes,
            "source_root": str(source), "target_root": str(draft), "errors": errors, "manual": manual}


TOKEN = r"[+\-−]?(?:\d+(?:[.,]\d+)?|\.\d+)(?:[eE][+\-]?\d+)?"
UNITS = r"(?:µm|μm|nm|mm|cm|km|ms|µs|μs|ns|kg|mg|kHz|MHz|GHz|Hz|mV|kV|mA|s|m|V|A|W|Pa|dB|°C|K|%|秒|毫秒|微米)"
SIGNALS = r"\b(?:no|not|never|without|neither|only|unless|may|might|significant(?:ly)?|caus(?:e[ds]?|al|ation)|associated|suggest(?:s|ed)?)\b|未|无|不|仅|可能|显著|导致|相关"
MATH = r"(?<!\\)\$\$[\s\S]*?(?<!\\)\$\$|(?<!\\)\$[^$\n]+?(?<!\\)\$|\\\([\s\S]*?\\\)|\\\[[\s\S]*?\\\]|\\begin\{(?:equation|align|gather|multline)\*?\}[\s\S]*?\\end\{(?:equation|align|gather|multline)\*?\}"


def protections(text):
    return {"numbers_and_units": [ws(m.group()) for m in re.finditer(
                rf"(?<![\w.]){TOKEN}(?:\s*{UNITS}(?![A-Za-z]))?", text)],
            "comparison": re.findall(r"(?<!\\)[<>=≤≥≠]|\\(?:leq?|geq?|ne)\b", text),
            "citations": [key.strip() for item in commands(text, CITES) for arg in item["args"] for key in arg.split(",")],
            "math": [re.sub(r"\s+", "", m.group()) for m in re.finditer(MATH, text)],
            "signals": [m.group().casefold() for m in re.finditer(SIGNALS, text, re.I)]}


def audit_edits(args):
    index = load(args.source_index)
    sources = {s["segment_id"]: s for record in (index if isinstance(index, list) else [index])
               for s in record["segments"] if ws(s["text"]) and not s.get("margin_candidate")}
    edits = load(args.edits)
    if isinstance(edits, dict):
        edits = edits["edits"]
    originals = Locator(args.sources.resolve(strict=True)) if args.sources else None
    target = Locator(args.draft.resolve(strict=True))
    coverage, locations = Counter(), Counter()
    rows, errors, manual = [], [], []
    claimed = []
    for entry in edits:
        ids = entry["source_ids"]
        reason = ws(entry["reason"])
        kind = entry["change_type"]
        if not ids or not entry["targets"] or not reason:
            raise ValueError("Each edit needs source_ids, targets, change_type and reason")
        coverage.update(ids)
        for sid in ids:
            claimed.append((sid, kind))
            if sid not in sources:
                errors.append(f"Unknown source segment {sid}")
        before = "\n".join(sources[sid]["text"] for sid in ids if sid in sources)
        specs = []
        for spec in entry["targets"]:
            try:
                resolved = target.unique(spec)
                specs.append(resolved)
                key = (resolved["file"], resolved["segment_id"], resolved["short_quote"])
                locations[key] += 1
            except Review as exc:
                errors.append(str(exc))
        after = "\n".join(s["short_quote"] for s in specs)
        old, new = protections(before), protections(after)
        changes = {key: {"removed": list((Counter(old[key]) - Counter(new[key])).elements()),
                         "added": list((Counter(new[key]) - Counter(old[key])).elements())}
                   for key in old if Counter(old[key]) != Counter(new[key])}
        if any(old[key] != new[key] and Counter(old[key]) == Counter(new[key])
               for key in ("comparison", "numbers_and_units", "citations", "math")):
            manual.append(f"{ids}: protected items changed order")
        if "signals" in changes:
            manual.append(f"{ids}: negation, qualification or claim strength changed")
        substantive = set(changes).difference({"signals"})
        authority = entry.get("authority")
        verified_authority = None
        if authority and isinstance(authority, dict) and originals:
            try:
                verified_authority = originals.unique(authority)
            except Review as exc:
                manual.append(str(exc))
        if substantive and not verified_authority:
            manual.append(f"{ids}: protected values, units, comparisons, formulas or citation keys changed")
        if substantive and verified_authority and "numbers_and_units" in substantive and kind == "unit_conversion" and not entry.get("conversion"):
            manual.append(f"{ids}: unit conversion requires an explicit conversion expression")
        if (len(ids) != 1 or len(entry["targets"]) != 1) and kind not in {"split", "merge", "restructure"}:
            manual.append(f"{ids}: record the split/merge mapping and its reason")
        rows.append({"source_ids": ids, "targets": specs, "change_type": kind, "reason": reason,
                     "before": old, "after": new, "changes": changes, "authority": verified_authority})
    for sid in set(sources).difference(coverage):
        errors.append(f"Uncovered source segment {sid}")
    for sid, count in coverage.items():
        if count > 1 and any(kind not in {"split", "restructure"} for key, kind in claimed if key == sid):
            errors.append(f"Duplicate source mapping {sid}")
    for key, count in locations.items():
        if count > 1 and not all(r["change_type"] in {"merge", "restructure"} for r in rows
                                 if any((p["file"], p["segment_id"], p["short_quote"]) == key for p in r["targets"])):
            errors.append(f"Duplicate target mapping {key[0]} {key[1]}")
    order = {key: pos for pos, key in enumerate(sources)}
    mapping = [order[sid] for sid, _ in claimed if sid in order]
    if mapping != sorted(mapping):
        manual.append("Source paragraph order changed. Confirm the actual target sequence and justification.")
    return {"status": "review" if errors or manual else "checked", "edits": rows,
            "errors": errors, "manual": manual,
            "source_files": input_inventory(originals.root) if originals else {},
            "source_root": str(originals.root) if originals else None,
            "target_root": str(target.root),
            "target_files": {v["path"]: v["sha256"] for v in target.records.values()},
            "note": "Read both versions for semantic equivalence and scope, especially for translated text."}


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    extract_cmd = sub.add_parser("extract")
    extract_cmd.add_argument("file", type=Path)
    extract_cmd.add_argument("--pages")
    discover_cmd = sub.add_parser("discover")
    discover_cmd.add_argument("sources", type=Path)
    discover_cmd.add_argument("--draft", type=Path)
    discover_cmd.add_argument("--task", type=Path)
    discover_cmd.add_argument("--query", action="append", default=[])
    discover_cmd.add_argument("--limit", type=int, default=3)
    discover_cmd.add_argument("--budget", type=int, default=12)
    discover_cmd.add_argument("--include-brief", action="store_true")
    verify_cmd = sub.add_parser("verify")
    verify_cmd.add_argument("decisions", type=Path)
    verify_cmd.add_argument("sources", type=Path)
    verify_cmd.add_argument("draft", type=Path)
    edits_cmd = sub.add_parser("audit-edits")
    edits_cmd.add_argument("source_index", type=Path)
    edits_cmd.add_argument("edits", type=Path)
    edits_cmd.add_argument("--draft", required=True, type=Path)
    edits_cmd.add_argument("--sources", type=Path)
    for mode in (extract_cmd, discover_cmd, verify_cmd, edits_cmd):
        mode.add_argument("--report", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "extract":
            report = extract(args.file.resolve(strict=True), pages=args.pages)
        elif args.action == "discover":
            if args.limit < 1 or args.budget < 1:
                raise ValueError("Candidate and query limits must be positive")
            report = discover(args)
        elif args.action == "verify":
            report = verify(args)
        else:
            report = audit_edits(args)
        dump(report, args.report)
        return 0 if report["status"] == "checked" else 2
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, BadZipFile, ET.ParseError) as exc:
        dump({"status": "failed", "error": str(exc)}, args.report)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
