"""Discover independent articles and index evidence without inferring scientific facts."""
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from common import (Invalid, decode_json, digest, file_digest, nonempty, pointer_get,
                    pointer_part, read_json, within, write_json)

IDENTITY_FIELDS = ("source_id", "paper_id", "document_id")
META_FIELDS = ("doi", "title", "authors", "license", "source_sha256", "article_sha256")
PARA_IDS = ("paragraph_id", "para_id", "paragraphId", "jats_id")
TEXT_FIELDS = ("text", "paragraph_text", "raw_text", "content", "body", "paragraph")
PARA_GROUPS = {"paragraphs", "paras", "paragraph_records", "body_paragraphs"}
FILE_KEYS = ("file", "path", "material_file", "material_path", "filename", "json_file")
NAMES = {
    "manifest": "corpus-manifest.json", "primary": "primary-material.json",
    "secondary": "secondary-material.json", "aggregate": "material.json",
}
ITEM_ERRORS = (OSError, ValueError, ET.ParseError, TypeError, KeyError)


def first(record, keys):
    return next((record[key] for key in keys if nonempty(record.get(key))), None)


def doi_value(value):
    if not nonempty(value):
        return None
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", value.strip().lower())


def metadata(doc):
    if not isinstance(doc, dict):
        return {}
    result = {}
    for key in ("metadata", "article_metadata", "paper", "article", "source", "document"):
        if isinstance(doc.get(key), dict):
            result.update({name: doc[key][name] for name in (*IDENTITY_FIELDS, *META_FIELDS)
                           if doc[key].get(name)})
    result.update({key: doc[key] for key in (*IDENTITY_FIELDS, *META_FIELDS) if doc.get(key)})
    return result


def same_article(a, b):
    a_id, b_id = first(a, IDENTITY_FIELDS), first(b, IDENTITY_FIELDS)
    a_doi, b_doi = doi_value(a.get("doi")), doi_value(b.get("doi"))
    return (a_id and a_id == b_id) or (a_doi and a_doi == b_doi)


def article_role(value):
    return value if isinstance(value, str) and value in ("primary", "secondary") else None


def manifest_entries(doc):
    if isinstance(doc, dict):
        for name in ("sources", "papers", "articles", "documents", "materials", "corpus"):
            if isinstance(doc.get(name), (list, dict)):
                return manifest_entries(doc[name])
        entries = []
        for key, row in doc.items():
            if isinstance(row, dict) and (key in ("primary", "secondary") or
                                          set(row) & set((*IDENTITY_FIELDS, "doi", *FILE_KEYS))):
                row = dict(row)
                if key in ("primary", "secondary"):
                    row.setdefault("role", key)
                else:
                    row.setdefault("source_id", key)
                entries.append(row)
    elif isinstance(doc, list) and all(isinstance(row, dict) for row in doc):
        entries = doc
    else:
        raise Invalid("manifest must contain a list or keyed object of source records")
    if not entries:
        raise Invalid("manifest contains no source records")
    return entries


def resources_paths(root):
    """Read relative file scalars from the platform's simple resource manifest."""
    config = root / "environment" / "resources.yaml"
    if not config.is_file():
        return config, []
    config = within(root, "environment/resources.yaml")
    results = []
    for line in config.read_text(encoding="utf-8-sig").splitlines():
        match = re.match(r"^\s*(?:-\s*)?(?:[\w-]+\s*:\s*)?['\"]?([^'\"#]+?\.(?:json|xml))['\"]?\s*(?:#.*)?$", line)
        if not match:
            continue
        name = match.group(1).strip()
        path = config.parent / name
        if Path(name).is_absolute() or not path.resolve().is_relative_to(root):
            continue
        if path.is_file():
            results.append(path.resolve())
    return config, results


def json_rows(value, source_aliases, source=None, path="", container="", root=True, modern=False):
    ids = (*PARA_IDS, "paragraphID", "jats_paragraph_id", "pid") if modern else PARA_IDS
    texts = (*TEXT_FIELDS, "markdown") if modern else TEXT_FIELDS
    if isinstance(value, list):
        for index, child in enumerate(value):
            yield from json_rows(child, source_aliases, source, f"{path}/{index}", container, False, modern)
    elif isinstance(value, dict):
        explicit = first(value, IDENTITY_FIELDS)
        if explicit:
            source = source_aliases.get(explicit)
        declared_doi = doi_value(value.get("doi"))
        grouped = not root and (container in {"sources", "papers", "documents", "articles", "materials"}
                                or any(key in value for key in PARA_GROUPS))
        if grouped and declared_doi:
            from_doi = source_aliases.get(declared_doi)
            source = from_doi if not explicit or from_doi == source else None
        section_is_paragraphs = container in PARA_GROUPS
        pid = first(value, ids)
        if not pid and section_is_paragraphs:
            pid = first(value, ("id",))
        raw = first(value, texts)
        if source and pid and raw:
            text_key = next(key for key in texts if value.get(key) == raw)
            yield source, pid, raw, {"type": "json_pointer", "value": f"{path}/{text_key}"}
        for key, child in value.items():
            child_path = f"{path}/{pointer_part(key)}"
            if section_is_paragraphs and source:
                if nonempty(child) and not raw:
                    yield source, key, child, {"type": "json_pointer", "value": child_path}
                elif isinstance(child, dict) and key not in texts:
                    if not first(child, (*ids, "id")) and first(child, texts):
                        record = {**child, "paragraph_id": key}
                        yield from json_rows(record, source_aliases, source, child_path, container, False, modern)
                        continue
            if isinstance(child, (dict, list)):
                child_source = source
                if key in source_aliases and container in {"sources", "papers", "documents", "articles", "materials"}:
                    child_source = source_aliases[key]
                child_container = container if section_is_paragraphs and isinstance(child, dict) else key
                yield from json_rows(child, source_aliases, child_source, child_path, child_container, False, modern)


def explicit_aggregate_sources(value, groups=False, root=True):
    """Expose only names actually used to attribute a row or a real paper group."""
    if isinstance(value, list):
        for child in value:
            yield from explicit_aggregate_sources(child, groups, False)
    elif isinstance(value, dict):
        if not root:
            source = first(value, IDENTITY_FIELDS)
            if source:
                yield {**(metadata(value) if groups or any(key in value for key in PARA_GROUPS) else {}),
                       "source_id": source}
            elif groups and doi_value(value.get("doi")):
                yield metadata(value)
        for key, child in value.items():
            papers = key in {"sources", "papers", "documents", "articles", "materials"}
            if groups and isinstance(child, dict) and any(field in child for field in PARA_GROUPS):
                yield {**metadata(child), "source_id": first(child, IDENTITY_FIELDS) or key}
            yield from explicit_aggregate_sources(child, papers, False)


def mapped_rows(doc, entry):
    rows = pointer_get(doc, entry["rows"])
    if isinstance(rows, list):
        if entry["id"] == "@key":
            raise Invalid("@key requires a dictionary keyed by paragraph ID")
        pairs = enumerate(rows)
    elif isinstance(rows, dict):
        pairs = rows.items()
    else:
        raise Invalid("mapping rows must resolve to an array or object")
    where = entry.get("where", {})
    if not isinstance(where, dict):
        raise Invalid("mapping where must be an object from pointers to values")
    for key, item in pairs:
        if any(pointer_get(item, path) != value for path, value in where.items()):
            continue
        pid = key if entry["id"] == "@key" else pointer_get(item, entry["id"])
        text = pointer_get(item, entry["text"])
        if not nonempty(pid) or not nonempty(text):
            raise Invalid(f"mapping row {key!r} needs a paragraph ID and text")
        path = f"{entry['rows']}/{pointer_part(key)}{entry['text']}"
        yield entry["source_id"], pid, text, {"type": "json_pointer", "value": path}


def xml_name(element):
    return element.tag.rsplit("}", 1)[-1]


def xml_body(data):
    if re.search(r"<!\s*ENTITY\b", data.decode("utf-8-sig"), re.IGNORECASE):
        raise Invalid("XML entity declarations are unsupported")
    return ET.fromstring(data)


def xml_metadata(root, modern=False):
    result = {}
    authors = []
    for front in (item for item in root if xml_name(item) == "front"):
        for item in front.iter():
            name = xml_name(item)
            if name == "article-id" and item.get("pub-id-type") == "doi":
                result["doi"] = "".join(item.itertext())
            elif name == "article-title" and "title" not in result:
                result["title"] = "".join(item.itertext())
            elif name == "license" and "license" not in result:
                result["license"] = item.get("{http://www.w3.org/1999/xlink}href") or "".join(item.itertext())
            elif modern and name == "contrib" and item.get("contrib-type") == "author":
                author = next((child for child in item if xml_name(child) in {"name", "string-name", "collab"}), None)
                if author is not None:
                    parts = {xml_name(child): "".join(child.itertext()).strip() for child in author}
                    full = " ".join(parts.get(key, "") for key in ("given-names", "surname")).strip()
                    authors.append(full or "".join(author.itertext()).strip())
    if authors:
        result["authors"] = [author for author in authors if author]
    return result


def xml_rows(root, source, allow_xpath, gaps, attachments, file):
    def visit(element, path, area, attachment, paragraph):
        name = xml_name(element)
        if name in {"body", "abstract", "back"}:
            area = name
        if name in {"table-wrap", "fig", "caption", "fn"}:
            attachment = {"type": name, "id": element.get("id"), "xpath": path}
        if name == "p" and (area or attachment):
            pid = element.get("id")
            paragraph = pid or path if allow_xpath else pid
            raw = "".join(element.itertext())
            if raw.strip() and (pid or allow_xpath):
                locator = {"type": "xpath", "value": path}
                if attachment:
                    locator["attachment"] = attachment
                yield source, pid or path, raw, locator
            elif raw.strip():
                gaps.add("XML paragraphs without a supplied paragraph ID")
        if name in {"caption", "fn", "th", "td"}:
            raw = "".join(element.itertext())
            if raw.strip():
                attached_paragraphs = [child.get("id") for child in element.iter()
                                       if xml_name(child) == "p" and child.get("id")]
                attachments.append({"source_id": source, "file": file, "kind": name, "text": raw,
                                    "locator": {"type": "xpath", "value": path, "attachment": attachment},
                                    "paragraph_ids": attached_paragraphs or ([paragraph] if paragraph else [])})
        if name in {"graphic", "inline-graphic", "media", "supplementary-material"}:
            gaps.add("Linked figures, media or supplementary materials lack inline content")
        counts = {}
        for child in element:
            tag = xml_name(child)
            counts[tag] = counts.get(tag, 0) + 1
            step = tag if child.tag == tag else f"*[local-name()='{tag}']"
            yield from visit(child, f"{path}/{step}[{counts[tag]}]", area, attachment, paragraph)

    name = xml_name(root)
    step = name if name == root.tag else f"*[local-name()='{name}']"
    yield from visit(root, f"/{step}[1]", None, None, None)


def questions_of(case, task):
    questions = []
    for key in ("questions", "required_questions"):
        rows = case.get(key, [])
        if isinstance(rows, dict):
            rows = rows.values()
        elif isinstance(rows, str):
            rows = [rows]
        for row in rows:
            value = first(row, ("question", "text", "prompt", "description")) if isinstance(row, dict) else row
            if nonempty(value) and value.strip() not in questions:
                questions.append(value.strip())
    for line in task.splitlines():
        line = re.sub(r"^\s*(?:#+\s*|[-*]\s+|\d+[.)、]\s*)", "", line).strip()
        if line.endswith(("?", "？")) and line not in questions:
            questions.append(line)
    return questions


def build_index(root, options, modern=False):
    root = Path(root).resolve()
    warnings, errors, fingerprints, unavailable = [], [], {}, []
    paragraphs, blocked, gap_notes, attachments = {}, set(), set(), []

    def diagnostic(target, category, detail, file=None, source=None):
        record = {"category": category, "detail": str(detail)}
        if file:
            record["file"] = str(file)
        if source:
            record["source_id"] = source
        target.append(record)

    def relative(path):
        return path.relative_to(root).as_posix()

    def contents(path):
        data = path.read_bytes()
        fingerprints[relative(path)] = digest(data)
        return data

    def payload(path):
        return decode_json(contents(path))

    case_file, task_file = within(root, "case.json"), within(root, "task.md")
    case = payload(case_file)
    if not isinstance(case, dict) or not nonempty(case.get("case_id")) or "output_contract" not in case:
        raise Invalid("case.json needs a case_id and output_contract")
    task = contents(task_file).decode("utf-8-sig")
    config, declared = resources_paths(root)
    if config.is_file():
        contents(config)

    def discover(key):
        explicit = options.get(key)
        if explicit:
            return within(root, explicit)
        direct = root / NAMES[key]
        if direct.is_file():
            return within(root, NAMES[key])
        alternatives = sorted(set(
            declared_path for declared_path in declared if declared_path.name == NAMES[key]
        ) or {within(root, relative(path)) for path in root.rglob(NAMES[key]) if path.is_file()})
        if len(alternatives) > 1:
            diagnostic(errors, "ambiguous_material", f"use --{key} to select one",
                       ", ".join(map(relative, alternatives)))
            return None
        return alternatives[0] if alternatives else direct

    mapping = []
    if options.get("mapping") or options.get("mapping_snapshot"):
        if options.get("mapping_snapshot"):
            frozen = options["mapping_snapshot"]
            relative_map = frozen.get("input_relative")
            if relative_map:
                require_mapping = within(root, relative_map)
                if digest(require_mapping.read_bytes()) != frozen["sha256"]:
                    raise Invalid("mapping file fingerprint changed")
            entries = frozen["contents"]
        else:
            entries = read_json(options["mapping"])
        if isinstance(entries, dict):
            entries = entries.get("sources")
        if not isinstance(entries, list) or any(not isinstance(row, dict) for row in entries):
            raise Invalid("mapping must provide a sources array")
        mapping = entries

    manifest_path = discover("manifest")
    manifest = []
    if manifest_path and manifest_path.is_file():
        try:
            manifest = manifest_entries(payload(manifest_path))
        except ITEM_ERRORS as error:
            diagnostic(errors, "parse_failure", error, relative(manifest_path))
    elif manifest_path:
        diagnostic(warnings, "missing_manifest", "using article metadata where available", relative(manifest_path))

    sources, aliases, sources_by_path = {}, {}, {}
    unusable = set()

    def register(row, path=None, role=None):
        meta = metadata(row)
        source = first(meta, IDENTITY_FIELDS) or doi_value(meta.get("doi"))
        if not source:
            diagnostic(errors, "missing_identity", "article requires an article ID or DOI", path)
            return None
        prior = sources.get(source)
        doi = doi_value(meta.get("doi"))
        other = aliases.get(doi)
        if doi and other and other != source:
            diagnostic(errors, "identity_conflict", f"DOI is already assigned to {other}", path, source)
            unusable.update((source, other))
        if prior and prior.get("doi") and doi and doi_value(prior["doi"]) != doi:
            diagnostic(errors, "identity_conflict", "same article ID has different DOI", path, source)
            unusable.add(source)
        if prior is None:
            sources[source] = {**{key: meta[key] for key in META_FIELDS if key in meta}, "source_id": source}
        if role:
            sources[source]["role"] = role
        aliases[source] = source
        if doi:
            aliases[doi] = source
        return source

    def entry_path(entry):
        name = first(entry, FILE_KEYS)
        if not name:
            return None
        if manifest_path:
            beside = manifest_path.parent / name
            if beside.is_file():
                return within(root, beside.relative_to(root))
        return within(root, name)

    manifest_files = {}
    for entry in manifest:
        try:
            path = entry_path(entry)
            role = article_role(entry.get("role"))
            if not role and path:
                role = next((key for key in ("primary", "secondary") if NAMES[key] == path.name), None)
            source = register(entry, relative(path) if path else None, role)
            if source and path:
                if path in manifest_files and manifest_files[path][0] != source:
                    unusable.update((source, manifest_files[path][0]))
                    diagnostic(errors, "identity_conflict", "multiple articles point to the same file",
                               relative(path), source)
                manifest_files[path] = (source, entry)
        except ITEM_ERRORS as error:
            diagnostic(errors, "invalid_manifest_entry", error)

    for role in ("primary", "secondary"):
        path = discover(role)
        if not path or path in manifest_files:
            continue
        assigned = [(other, source) for other, (source, _) in manifest_files.items()
                    if sources.get(source, {}).get("role") == role and other.is_file()]
        if options.get(role) and len(assigned) == 1:
            other, source = assigned[0]
            del manifest_files[other]
            manifest_files[path] = (source, {"role": role})
        elif not assigned:
            manifest_files[path] = (None, {"role": role})
    for path in declared:
        if path.suffix.lower() == ".xml" and path not in manifest_files:
            manifest_files[path] = (None, {})
    for entry in mapping:
        if not nonempty(entry.get("source_id")) or not nonempty(entry.get("file")):
            raise Invalid("mapping entry requires source_id and file")
        path = within(root, entry["file"])
        expected, old_entry = manifest_files.get(path, (None, {}))
        if expected and expected != entry["source_id"]:
            raise Invalid(f"mapping source conflicts with manifest: {relative(path)}")
        if old_entry.get("_mapping"):
            raise Invalid(f"duplicate mappings for {relative(path)}")
        manifest_files[path] = (entry["source_id"], {**old_entry, "_mapping": entry})

    def add(rows, file, origin):
        for source, pid, raw, locator in rows:
            key = source, pid
            if key in blocked or source in unusable:
                continue
            if key in paragraphs:
                if " ".join(raw.split()) != " ".join(paragraphs[key]["text"].split()):
                    blocked.add(key)
                    del paragraphs[key]
                    diagnostic(errors, "paragraph_conflict", f"conflicting text for paragraph {pid}", file, source)
                continue
            paragraphs[key] = {"source_id": source, "paragraph_id": pid, "text": raw, "file": file,
                               "locator": locator, "origin": origin}

    used_hashes = {}
    for path, (expected, entry) in manifest_files.items():
        file = relative(path)
        specification = entry.get("_mapping")
        role = article_role(entry.get("role")) or article_role(sources.get(expected, {}).get("role"))
        if not path.is_file():
            if not expected and role:
                matches = [key for key, meta in sources.items() if meta.get("role") == role]
                expected = matches[0] if len(matches) == 1 else None
            if expected or path.name not in NAMES.values() or role:
                diagnostic(unavailable, "missing_material", "expected independent original is absent", file, expected)
            continue
        try:
            data = contents(path)
            if entry.get("file_sha256") and fingerprints[file] != entry["file_sha256"].lower():
                raise Invalid("file_sha256 differs from the supplied file")
            is_xml = path.suffix.lower() == ".xml" or specification and specification.get("format") == "jats"
            document = xml_body(data) if is_xml else decode_json(data)
            meta = xml_metadata(document, modern=modern) if is_xml else metadata(document)
            if not expected:
                matches = [key for key, registered in sources.items() if same_article(meta, registered)]
                if len(matches) > 1:
                    raise Invalid("document identity matches several manifest articles")
                if matches:
                    expected = matches[0]
                elif manifest and not specification:
                    raise Invalid("document identity does not match a manifest article")
            if expected:
                if (first(meta, IDENTITY_FIELDS) and first(meta, IDENTITY_FIELDS) != expected
                        and aliases.get(first(meta, IDENTITY_FIELDS)) != expected):
                    raise Invalid(f"article ID disagrees with {expected}")
                recorded = sources.get(expected, {})
                for key in ("doi", "title", "authors"):
                    old, new = recorded.get(key), meta.get(key)
                    if key == "doi":
                        old, new = doi_value(old), doi_value(new)
                    if old and new and old != new:
                        raise Invalid(f"article {key} disagrees with manifest for {expected}")
                register({**meta, "source_id": expected}, file, role)
                for key in META_FIELDS:
                    if meta.get(key) and not sources[expected].get(key):
                        sources[expected][key] = meta[key]
            else:
                expected = register(meta, file, role)
            if not expected or expected in unusable:
                raise Invalid("independent article identity is unresolved")
            other = used_hashes.get(fingerprints[file])
            if other and other != expected:
                unusable.update((other, expected))
                raise Invalid(f"file bytes are also assigned to {other}")
            used_hashes[fingerprints[file]] = expected
            sources_by_path.setdefault(expected, []).append(file)
            if is_xml:
                xpath = bool(specification and specification.get("missing_id") == "xpath")
                rows = list(xml_rows(document, expected, xpath, gap_notes, attachments, file))
            elif specification:
                rows = list(mapped_rows(document, specification))
            else:
                rows = list(json_rows(document, aliases, expected, modern=modern))
            if not rows:
                diagnostic(unavailable, "missing_paragraphs", "no identified paragraph records", file, expected)
            if any(row[0] != expected for row in rows):
                raise Invalid("article file contains paragraphs assigned to another article")
            add(rows, file, "independent")
        except ITEM_ERRORS as error:
            message = str(error)
            category = ("identity_conflict" if "disagree" in message or "identity" in message
                        or "also assigned" in message else "hash_mismatch" if "file_sha256" in message
                        else "parse_failure")
            diagnostic(unavailable, category, message, file, expected)

    aggregate_path = discover("aggregate")
    if aggregate_path and aggregate_path.is_file() and aggregate_path not in manifest_files:
        try:
            aggregate = payload(aggregate_path)
            if isinstance(aggregate, dict):
                aggregate = {key: value for key, value in aggregate.items()
                             if key not in (*IDENTITY_FIELDS, "doi", "title", "authors")}
            if modern and not sources:
                for row in explicit_aggregate_sources(aggregate):
                    register(row, relative(aggregate_path))
            add(json_rows(aggregate, aliases, modern=modern), relative(aggregate_path), "aggregate")
        except ITEM_ERRORS as error:
            diagnostic(unavailable, "parse_failure", error, relative(aggregate_path))
    if modern:
        independent = {}
        for source in sorted(sources, key=lambda key: (sources[key].get("role") != "primary", key)):
            text = sorted(" ".join(row["text"].split()) for row in paragraphs.values()
                          if row["source_id"] == source and row["origin"] == "independent")
            if not text or source in unusable:
                continue
            fingerprint = digest("\n".join(text).encode("utf-8"))
            if fingerprint in independent:
                other = independent[fingerprint]
                unusable.add(source)
                diagnostic(unavailable, "duplicate_article_text",
                           f"independent paragraph corpus duplicates {other}; verify article identity", source=source)
            else:
                independent[fingerprint] = source
    for key in list(paragraphs):
        if key[0] in unusable:
            del paragraphs[key]
    for source, meta in sources.items():
        rows = [row for row in paragraphs.values() if row["source_id"] == source]
        meta["paragraph_count"] = len(rows)
        meta["aggregate_paragraph_count"] = sum(row["origin"] == "aggregate" for row in rows)
        meta["files"] = sorted(sources_by_path.get(source, []))
        meta["status"] = ("available" if any(row["origin"] == "independent" for row in rows)
                          else "aggregate_only" if rows else "unavailable")
        material_diagnostics = unavailable + errors if modern else unavailable
        meta["unavailable_reasons"] = [item for item in material_diagnostics if item.get("source_id") == source]
    errors.extend(unavailable)
    index = {"input_dir": str(root), "options": options, "case_id": case["case_id"], "files": fingerprints,
             "case_sha256": fingerprints["case.json"], "task_sha256": fingerprints["task.md"],
             "source_ids": sorted(sources), "sources": sources, "paragraphs": list(paragraphs.values()),
             "paragraph_counts": {key: item["paragraph_count"] for key, item in sources.items()},
             "attachments": [item for item in attachments if item["source_id"] not in unusable],
             "incomplete": sum(meta["status"] == "available" for meta in sources.values()) < 2 or bool(errors),
             "warnings": warnings, "errors": errors, "unavailable_content": sorted(gap_notes)}
    if modern:
        index.update({"schema_version": "1.0", "paragraph_count": len(paragraphs),
                      "materials": [{**sources[key],
                                     "file_sha256": {name: fingerprints[name] for name in sources[key]["files"]}}
                                    for key in sorted(sources)],
                      "failed_materials": unavailable,
                      "expected_independent_sources": max(2, len(sources))})
    summary = {"case_id": case["case_id"], "task": task, "questions": questions_of(case, task),
               "output_contract": case["output_contract"], "sources": sources, "warnings": warnings,
               "errors": errors, "unavailable_content": index["unavailable_content"]}
    if modern and case.get("entity_types"):
        summary["entity_types"] = case["entity_types"]
    return index, summary


def save_index(root, output, options):
    options = dict(options)
    if options.get("mapping"):
        path = Path(options.pop("mapping")).resolve()
        material_root = Path(root).resolve()
        raw = path.read_bytes()
        options["mapping_snapshot"] = {"contents": decode_json(raw), "sha256": digest(raw),
                                       "input_relative": (path.relative_to(material_root).as_posix()
                                                          if path.is_relative_to(material_root) else None)}
    index, summary = build_index(root, options, modern=True)
    write_json(output, index)
    write_json(Path(output).with_name("intake-summary.json"), summary)
    return index


def current_index(path, case_path=None, expected=None, input_dir=None):
    index = read_json(path)
    if expected and file_digest(path) != expected:
        raise Invalid("material index fingerprint changed; rebuild the candidate")
    root = Path(input_dir if input_dir else index["input_dir"]).resolve()
    if case_path and Path(case_path).resolve() != root / "case.json":
        raise Invalid("case path differs from the indexed case")
    for name, expected_hash in index["files"].items():
        try:
            actual_hash = file_digest(within(root, name))
        except OSError as error:
            raise Invalid(f"indexed input missing: {name}; run index again") from error
        if actual_hash != expected_hash:
            raise Invalid(f"indexed input fingerprint changed: {name}; run index again")
    rebuilt, summary = build_index(root, index["options"], modern="schema_version" in index)
    rebuilt["input_dir"] = index["input_dir"]
    if rebuilt != index:
        raise Invalid("indexed inputs or discovery changed; run index again")
    return index, summary
