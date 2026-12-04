"""Apply shared evidence checks with the standalone audit's issue policy."""

import re
from collections import Counter, defaultdict

from links import literals
from review import FINISHED, WARNINGS, assess, tokens, validate_record
from term_review import matches, source_terms


INCOMPLETE = ("untranslated", "unreadable")
PLACEHOLDER = re.compile(
    r"(?<![A-Za-z0-9_])(?:TODO|TBD|TBC)(?![A-Za-z0-9_])"
    r"|[\[【（(]\s*(?:未译|待译|待翻译|译文待补|translation pending)\s*[\]】）)]"
    r"|^\s*(?:未译|待译|待翻译|译文待补)\s*$",
    re.I,
)
BRACKET = re.compile(r"(?<!\!)[\[［]\s*\d+[a-z]?(?:\s*[,;；，、–—-]\s*\d+[a-z]?)*\s*[\]］](?!\()")
BRACKET_FORMS = str.maketrans("［］;；", "[],,")
THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?:,|[^\d]|$))")
TERMS_ALREADY_MAPPED = {"glossary_id_missing", "glossary_id_unmatched", "glossary_id_unknown",
                        "term_missing", "possible_untranslated", "link_mismatch", "quantity_mismatch",
                        "formula_mismatch", "citation_mismatch", "label_mismatch"}


def completed(data):
    return (data["status"] in FINISHED and bool(data["target"].strip()) and
            (data["status"] != "preserved" or data["source"] == data["target"]) and
            (data["status"] != "translated" or PLACEHOLDER.search(data["target"]) is None))


def state_checks(data, source, findings, context):
    status, text, note = (data[field] for field in ("status", "target", "translation_note"))
    if status not in FINISHED + INCOMPLETE:
        findings.malformed("invalid_or_unfinished_status", f"Unsupported translation status: {status!r}.",
                           status=status, **context)
    elif status in INCOMPLETE:
        findings.add("invalid_or_unfinished_status", "This segment is still incomplete.",
                     status=status, **context)
        if not note.strip():
            findings.add("missing_incomplete_reason", "An incomplete segment needs a concrete reason.", **context)
        if text.strip():
            findings.add("incomplete_target_not_empty", "Use an empty target for an unreadable or untranslated segment.",
                         **context)
    elif not text.strip():
        code = "empty_preserved_target" if status == "preserved" else "empty_target"
        findings.add(code, "A finished segment needs a nonblank target.", **context)
    if not note.strip():
        findings.add("missing_translation_note", "A translation note is required.", **context)
    if status == "preserved" and text.strip() and text != source["source"]:
        findings.add("preserved_text_mismatch", "Preserved text must reproduce the source exactly.", **context)
    if status == "translated":
        match = PLACEHOLDER.search(text)
        if match:
            findings.add("placeholder_target", "A translated segment still contains a placeholder.",
                         value=match.group(), **context)
        if (source["source_location"]["role"].lower() in {"body", "paragraph", "text", "prose"} and
                text.strip() == source["source"].strip() and re.search(r"[A-Za-z]{2,}", text)):
            findings.add("verbatim_translated_prose", "The translated prose repeats the English source.",
                         severity="warning", **context)


def protection_values(text, protected):
    groups, _ = tokens(text, protected, detailed=True, citation=BRACKET)
    numbers = [(THOUSANDS.sub("", number), unit) for number, unit in groups["quantity"]]
    values = {
        "number": [number for number, _ in numbers],
        "unit": [f"{number} {unit}" for number, unit in numbers if unit],
        "bracket_citation": [value.translate(BRACKET_FORMS) for value in groups["citation"]],
        "formula": groups["formula"], "label": groups["label"],
        "url": [], "doi": [],
    }
    for kind, value, _, _ in literals(text, protected):
        values[kind].append(value)
    return values


def check_protection(source, target, protected, findings, context):
    before, after = [protection_values(text, protected) for text in (source, target)]
    for kind in before:
        left, right = Counter(before[kind]), Counter(after[kind])
        for delta, difference, severity, message in (
            ("missing", left - right, "error", "Source values are missing or occur too few times."),
            ("extra", right - left, "warning", "Target values were added or occur too many times."),
        ):
            if difference:
                findings.add(f"{delta}_{kind}", message, severity, category=kind,
                             count=sum(difference.values()), counts=dict(sorted(difference.items())),
                             entries=[{"value": value, "count": difference[value],
                                       "source_count": left[value], "target_count": right[value]}
                                      for value in sorted(difference)], **context)


def term_details(term):
    return {"term_id": term["term_id"], "source_term": term["source"], "target_term": term["target"],
            "allowed_targets": [term["target"], *term["aliases"]]}


def check_declarations(block, data, terms, finished, findings, context):
    declared = set(data["glossary_ids"])
    for term_id in sorted(declared - terms.keys()):
        findings.add("unknown_glossary_id", "The declared glossary ID is undefined.", term_id=term_id, **context)
    matching = {}
    if not finished:
        return matching
    for term_id, term in terms.items():
        applicable = not term["ids"] or block["id"] in term["ids"]
        hits = matches(block["source"], source_terms(term), term["case_sensitive"]) if applicable else []
        details = term_details(term)
        if hits:
            matching[term_id] = hits
            if term_id not in declared:
                findings.add("glossary_id_not_declared", "A term in the source is missing from glossary_ids.",
                             **details, source_matches=[hit.group() for hit in hits], **context)
        elif term_id in declared:
            findings.add("declared_term_not_in_source", "Review whether the declared term applies to this source.",
                         "warning", **details, **context)
    return matching


def check_occurrences(data, terms, matching, term_rows, findings, context):
    pending = defaultdict(list)
    for occurrence in term_rows:
        if occurrence["status"] == "pending":
            pending[occurrence["term_id"]].append(occurrence)
    for term_id in matching:
        term = terms[term_id]
        details = term_details(term)
        source_hits = matching[term_id]
        target_hits = matches(data["target"], details["allowed_targets"], term["case_sensitive"])
        open_occurrences = pending[term_id]
        if not open_occurrences and target_hits:
            continue
        fields = {**details, "source_matches": [hit.group() for hit in source_hits],
                  "target_matches": [hit.group() for hit in target_hits], "unmatched": open_occurrences}
        missing = not target_hits or len(target_hits) < len(source_hits)
        if missing:
            findings.add("glossary_target_missing", "An expected target term or occurrence is missing.",
                         **fields, **context)
        if term_id in data["glossary_ids"]:
            findings.add("declared_term_not_applied", "The declared term is not fully evidenced in the target.",
                         "error" if missing else "warning", **fields, **context)


def add_shared_issues(shared, findings, context):
    for issue in shared:
        code = issue["code"]
        if code in TERMS_ALREADY_MAPPED or ("resolution" in issue and code in WARNINGS):
            continue
        severity = "warning" if code in WARNINGS or code in {"term_alignment", "term_extra"} else "error"
        if code == "quantity_binding" and issue["source_count"] <= issue["target_count"]:
            severity = "warning"
        if code == "protected_mismatch" and issue["source_count"] < issue["target_count"]:
            severity = "warning"
        if code == "retired_target_term":
            code = "retired_target_term_present"
        message = {
            "semantic_polarity_binding": "An aligned object's predicate has opposite polarity in the translation.",
            "retired_target_term_present": "A retired target term is present.",
            "semantic_signal": "Review the change in cues for negation, uncertainty, or restriction.",
            "quantity_binding": "A quantity associated with a particular group changed.",
            "quantity_alignment": "Review group and quantity alignment in these clauses.",
        }.get(code, f"Review the reported {code.replace('_', ' ')} evidence.")
        findings.add(code, message, severity, **{k: v for k, v in issue.items() if k != "code"}, **context)


def check_translation(row, original, terms, glossary_supplied, findings):
    data = row.data
    source = original.data if original else data
    context = {"segment_id": row.id, "file": "translation", "line": row.line,
               "source_location": source["source_location"]}
    state_checks(data, source, findings, context)
    block = {"id": row.id, "source": source["source"], "source_location": source["source_location"],
             "protected": source.get("protected", [])}
    if glossary_supplied:
        matching = check_declarations(block, data, terms, data["status"] in FINISHED, findings, context)
    else:
        matching = {}
    if data["status"] not in FINISHED or not data["target"].strip():
        return
    check_protection(block["source"], data["target"], block["protected"], findings, context)
    if data["status"] == "preserved":
        return
    try:
        record = validate_record({"id": row.id, "text": data["target"], "glossary_ids": data["glossary_ids"],
                                  "term_links": data.get("term_links", []),
                                  "review_notes": data.get("review_notes", [])})
    except ValueError as exc:
        findings.malformed("invalid_field_type", str(exc), field="term_links or review_notes", **context)
        record = {"status": "translated", "text": data["target"], "glossary_ids": data["glossary_ids"],
                  "term_links": [], "review_notes": []}
    shared, occurrences = assess(block, record, list(terms.values()))
    check_occurrences(data, terms, matching, occurrences, findings, context)
    add_shared_issues(shared, findings, context)
