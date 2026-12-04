"""Audit parallel source and translation JSONL and render a bilingual Markdown file."""

import argparse
import sys
from collections import Counter
from pathlib import Path

from audit_checks import check_translation, completed
from audit_records import Findings, GlossaryHeaderError, parse_glossary, parse_ledger
from common import json_text, write_json, write_text
from records import digest
from result_contract import same_json


VERSION = "1.0.3"
COUNTERS = ("source_segments", "translation_segments", "complete_segments", "incomplete_segments")


def index_rows(rows, side, findings):
    indexed = {}
    for row in rows:
        if row.id in indexed:
            findings.add("duplicate_segment_id", "The segment ID is repeated in this ledger.",
                         file=side, line=row.line, first_line=indexed[row.id].line, segment_id=row.id)
        else:
            indexed[row.id] = row
    return indexed


def align(source, translation, source_supplied, findings):
    missing = [key for key in source if key not in translation]
    extra = [key for key in translation if key not in source]
    for key in missing:
        findings.add("missing_segment", "The source segment does not have a translation record.",
                     file="source", line=source[key].line, segment_id=key, source_location=source[key].location)
    for key in extra:
        findings.add("extra_segment", "The segment has no corresponding supplied source record.",
                     file="translation", line=translation[key].line, segment_id=key)

    in_source_order = [key for key in source if key in translation]
    in_translation_order = [key for key in translation if key in source]
    order_matches = in_source_order == in_translation_order if source_supplied else None
    if order_matches is False:
        for position, (expected, actual) in enumerate(zip(in_source_order, in_translation_order), 1):
            if expected != actual:
                findings.add("source_order_mismatch", "The common segment IDs first diverge at this position.",
                             file="translation", line=translation[actual].line, segment_id=actual,
                             position=position, expected_segment_id=expected, actual_segment_id=actual,
                             expected_source_line=source[expected].line)
                break
    for key in in_source_order:
        original, translated = source[key], translation[key]
        context = {"file": "translation", "line": translated.line, "segment_id": key,
                   "source_line": original.line, "source_location": original.location}
        if original.data["source"] != translated.data["source"]:
            findings.add("source_text_mismatch", "The copy of the source text differs from the source ledger.",
                         expected_source=original.data["source"], actual_source=translated.data["source"], **context)
        if not same_json(original.location, translated.location):
            findings.add("source_location_mismatch", "The complete source_location object differs.",
                         expected_location=original.location, actual_location=translated.location, **context)
    return missing, extra, order_matches


def coverage(source, translation, source_supplied):
    total = dict.fromkeys(COUNTERS, 0)
    pages, roles = {}, {}

    def add(row, field):
        total[field] += 1
        for page in row.pages:
            pages.setdefault(str(page), dict.fromkeys(COUNTERS, 0))[field] += 1
        roles.setdefault(row.location["role"], dict.fromkeys(COUNTERS, 0))[field] += 1

    for row in source.values():
        add(row, "source_segments")
    for row in translation.values():
        add(row, "translation_segments")
    expected = source if source_supplied else translation
    for key, row in expected.items():
        translated = translation.get(key)
        done = (translated is not None and completed(translated.data) and
                translated.data["source"] == row.data["source"] and same_json(translated.location, row.location))
        add(row, "complete_segments" if done else "incomplete_segments")
    return {"overall": total, "by_page": dict(sorted(pages.items(), key=lambda item: int(item[0]))),
            "by_role": dict(sorted(roles.items()))}


def page_label(row):
    groups = []
    for page in row.pages:
        if groups and groups[-1][-1] == page - 1:
            groups[-1].append(page)
        else:
            groups.append([page])
    if not groups:
        return row.location.get("anchor", "—")
    return ", ".join(str(group[0]) if len(group) == 1 else f"{group[0]}–{group[-1]}" for group in groups)


def sentence_label(location):
    value = location.get("sentence_range")
    if isinstance(value, list):
        return f"{value[0]}–{value[1]}"
    if isinstance(value, dict):
        return f"{value['start']}–{value['end']}"
    if value is not None:
        return str(value)
    if "sentence_start" in location:
        return f"{location['sentence_start']}–{location['sentence_end']}"
    return "—"


def cell(value):
    return value.replace("\\", "\\\\").replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>")


def render(source, translation, terms, glossary_supplied):
    parts = ["# 双语对照稿"]
    ordered = [*source, *(key for key in translation if key not in source)]
    for key in ordered:
        translated = translation.get(key)
        row = source.get(key) or translated
        data = translated.data if translated else {}
        location = row.location
        parts.extend([
            f"## {key}",
            f"- 页码：{page_label(row)}\n- 章节：{location['section'] or '—'}\n- 角色：{location['role']}\n"
            f"- 句次：{sentence_label(location)}\n- 状态：{data.get('status', 'missing')}\n"
            f"- 术语 ID：{', '.join(data.get('glossary_ids', [])) or '—'}\n"
            f"- 译注：{data.get('translation_note', '') or '—'}",
            "### 原文",
            row.data["source"] or "（无可读原文）",
            "### 译文",
            data.get("target") or "（无译文）",
        ])
    if glossary_supplied:
        table = [
            "| ID | 原词 | 锁定译名 | 来源段 | 原词别名 | 允许译名 | 废弃译名 | 备注 |\n"
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ]
        for key, term in terms.items():
            values = [key, term["source"], term["target"], term["source_segment_id"],
                      " || ".join(term["source_aliases"]), " || ".join(term["aliases"]),
                      " || ".join(term["retired_target_terms"]), term["note"]]
            table.append("| " + " | ".join(map(cell, values)) + " |")
        parts.extend(["## 锁定术语表", "\n".join(table)])
    return "\n\n".join(parts) + "\n"


def audit(raw, metadata):
    findings = Findings()
    source_supplied = "source" in raw
    glossary_supplied = "glossary" in raw
    originals, source_count = parse_ledger(raw.get("source", b""), "source", findings)
    translations, translation_count = parse_ledger(raw["translation"], "translation", findings)
    source = index_rows(originals, "source", findings)
    translation = index_rows(translations, "translation", findings)
    terms, glossary_count = parse_glossary(raw["glossary"], findings) if glossary_supplied else ({}, 0)
    missing, extra, order_matches = align(source, translation, source_supplied, findings)
    for term_id, term in terms.items():
        origin = term["source_segment_id"]
        if origin not in source and origin not in translation:
            findings.add("glossary_source_segment_missing", "The glossary provenance segment is absent from both ledgers.",
                         "warning", file="glossary", line=term["line"], term_id=term_id, segment_id=origin,
                         source_term=term["source"], target_term=term["target"])
    for key, row in translation.items():
        check_translation(row, source.get(key), terms, glossary_supplied, findings)
    counts = Counter(item["severity"] for item in findings.items)
    page_role = coverage(source, translation, source_supplied)
    if findings.format_errors:
        status = "invalid_input"
    elif counts["error"]:
        status = "error"
    else:
        status = "warning" if counts["warning"] else "passed"
    summary = {"source_records": source_count, "translation_records": translation_count,
               "glossary_records": glossary_count, "valid_source_segments": len(source),
               "valid_translation_segments": len(translation), "valid_glossary_terms": len(terms),
               "completed_count": page_role["overall"]["complete_segments"],
               "incomplete_count": page_role["overall"]["incomplete_segments"],
               "missing_segment_ids": missing, "extra_segment_ids": extra, "source_order_matches": order_matches,
               "error_count": counts["error"], "warning_count": counts["warning"],
               "input_error_count": findings.format_errors,
               "issues_by_code": dict(sorted(Counter(item["code"] for item in findings.items).items())),
               "coverage": page_role}
    note = ("Source alignment and conservative automated checks leave scientific interpretation for review."
            if source_supplied else
            "No source ledger was supplied. Each valid translation is extra to the empty source inventory.")
    return {"audit_version": VERSION, "audit_status": status, "input_files": metadata, "summary": summary,
            "issues": findings.items, "note": note}, render(source, translation, terms, glossary_supplied)


def same_file(first, second):
    return first == second or (first.exists() and second.exists() and first.samefile(second))


def input_output_paths(args):
    inputs = {key: getattr(args, key).resolve() for key in ("source", "translation", "glossary") if getattr(args, key)}
    outputs = [args.report.resolve(), args.render.resolve()]
    first, second = outputs
    if same_file(first, second) or first in second.parents or second in first.parents:
        raise ValueError("Report and render must be separate files.")
    for output in outputs:
        if output.is_dir():
            raise IsADirectoryError(f"Output path is a directory: {output}")
        for key, source in inputs.items():
            if same_file(output, source):
                raise ValueError(f"Output would overwrite the {key} input: {output}")
    return inputs, outputs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("translation", "report", "render"):
        parser.add_argument(f"--{key}", required=True, type=Path)
    for key in ("source", "glossary"):
        parser.add_argument(f"--{key}", type=Path)
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    try:
        inputs, (report_path, render_path) = input_output_paths(args)
        raw = {key: path.read_bytes() for key, path in inputs.items()}
        metadata = {key: {"path": str(inputs[key]), "bytes": len(value), "sha256": digest(value)}
                    for key, value in raw.items()}
        try:
            report, markdown = audit(raw, metadata)
        except GlossaryHeaderError as exc:
            raise ValueError(f"{inputs['glossary']}: {exc}") from exc
        write_json(report_path, report)
        write_text(render_path, markdown)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"audit_translation: {exc}", file=sys.stderr)
        return 1
    summary = report["summary"]
    print(json_text({"audit_status": report["audit_status"], "error_count": summary["error_count"],
                     "warning_count": summary["warning_count"], "report": str(report_path),
                     "render": str(render_path)}), end="")
    if summary["input_error_count"] or (args.strict and summary["error_count"]):
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
