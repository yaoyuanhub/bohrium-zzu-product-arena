"""Apply a complete editorial plan and emit the editable text and review records."""
import argparse
import bisect
import codecs
import re
from pathlib import Path

from common import decode, digest, execute, json_bytes, nonempty, publish, read_json, require

NUMBER = r"[+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-−]?\d+|[ \t]*[×x][ \t]*10(?:\^[+\-−]?\d+|[⁻⁺⁰¹²³⁴⁵⁶⁷⁸⁹]+))?"
NUMBER_TOKEN = r"(?<![\d.])" + NUMBER + r"(?!\d|\.\d)"
UNIT = r"(?:[%‰°]C?|(?:[kMGTcmdµμunpf]?)(?:Hz|Pa|mol|min|ohm|Ω|[gmsLVAJWKFSHTC])(?:/[A-Za-zµμΩ]+)?(?:[\^−⁻¹²³0-9]+)?)"
NUM_UNIT = re.compile(NUMBER_TOKEN + r"\s*(" + UNIT + r")(?![A-Za-z])")
RELATION = re.compile(r"<=|>=|!=|[≤≥≠≈<>±=−]|(?<=\d)[–—](?=\d)")
CITATION = re.compile(
    r"\[(?:\d+(?:\s*[,;–—-]\s*\d+)*)\]|"
    r"\([^()\r\n]*\b[A-Z][\w’'-]+[^()\r\n]*?\b(?:18|19|20)\d{2}[a-z]?\b[^()\r\n]*\)|"
    r"\b[A-Z][\w’'-]+(?:\s+et al\.)?\s*\((?:18|19|20)\d{2}[a-z]?\)|"
    r"\\(?:cite\w*|parencite|textcite)\*?(?:\[[^\]]*\])*\{[^{}]*\}"
)
CLAUSE = re.compile(r"[;；。！？]|,\s*(?=(?:but|whereas|while|however|and|or)\b)|\b(?:whereas|however|but|although)\b|但(?:是)?|而(?=另|组|对照)", re.I)
FIGURE = re.compile(r"(?:\b(?:fig(?:ure)?s?\.?|tables?|eq(?:uation)?s?\.?)\s*|[图表式]\s*)[A-Z]?\s*\d+(?:[.-]\d+)?(?:\(?[a-z]\)?)?", re.I)
FORMULA = re.compile(r"(?<!\\)\$\$[\s\S]+?(?<!\\)\$\$|(?<!\\)\$(?:\\.|[^$\r\n])+(?<!\\)\$|\\\([\s\S]+?\\\)|\\\[[\s\S]+?\\\]|\\(?:begin|end)\{[^{}]+\}")
CODE = re.compile(r"(\x60+)(?!\x60)[\s\S]+?(?<!\x60)\1(?!\x60)")
LATEX = re.compile(r"\\[A-Za-z]+\*?")
CUES = re.compile(r"\b(?:only|may|might|could|possibly|likely|suggests?|demonstrates?|prove[sd]?|"
                  r"caus(?:e[sd]?|al)|associat(?:e[sd]?|ion)|significan(?:t(?:ly)?|ce)|equivalen\w*|"
                  r"no|not|never|neither|unless|all|some|if|under|during|at least|at most|"
                  r"increas\w*|decreas\w*|higher|lower)\b|"
                  r"仅|只|可能|或许|提示|表明|证实|导致|相关|显著|等效|未|无|不|至少|至多|全部|升高|下降", re.I)
GROUP = re.compile(r"\b(?:group|cohort|arm|sample|layer|condition|batch)\s+[A-Z](?![a-z])|"
                   r"\b(?:control|treatment|placebo)(?: group)?\b|(?:组|层)[ \t]*[A-Z]\b|[A-Z][ \t]*(?:组|层)")


def warn(key, before, after):
    return {"key": key, "before": before, "after": after} if before != after else None


def citations(text):
    matches = list(CITATION.finditer(text))
    split_at = [match.end() for match in CLAUSE.finditer(text)
                if not any(start <= match.start() < end for start, end in
                           (citation.span() for citation in matches))]
    return [[match.group(), bisect.bisect_right(split_at, match.start()) + 1]
            for match in matches]


def tokens(pattern, text):
    return [match.group() for match in pattern.finditer(text)]


def mechanical(before, after):
    pairs = {
        "numbers": (tokens(re.compile(NUMBER_TOKEN), before), tokens(re.compile(NUMBER_TOKEN), after)),
        "units": (NUM_UNIT.findall(before), NUM_UNIT.findall(after)),
        "relations": (tokens(RELATION, before), tokens(RELATION, after)),
        "group_order": (tokens(GROUP, before), tokens(GROUP, after)),
        "citations": (tokens(CITATION, before), tokens(CITATION, after)),
        "citation_clause": (citations(before), citations(after)),
        "figure_table": (tokens(FIGURE, before), tokens(FIGURE, after)),
        "formula": (tokens(FORMULA, before), tokens(FORMULA, after)),
        "latex": (tokens(LATEX, before), tokens(LATEX, after)),
        "code": (tokens(CODE, before), tokens(CODE, after)),
        "scope_cues": ([x.casefold() for x in tokens(CUES, before)], [x.casefold() for x in tokens(CUES, after)]),
    }
    return [warning for key, pair in pairs.items() if (warning := warn(key, *pair))]


def short_quote(value, text, row_id):
    require(nonempty(value) and value in text, row_id + ": missing verbatim quote")


def claim_warnings(row, before, after, row_id):
    bindings = row.get("bindings", [])
    claims = row.get("claims", [])
    require(isinstance(bindings, list) and isinstance(claims, list), row_id + ": invalid bindings or claims")
    for pair in bindings:
        require(isinstance(pair, list) and len(pair) == 2, row_id + ": binding must contain two quotes")
        short_quote(pair[0], before, row_id)
        short_quote(pair[1], after, row_id)
    for index, pair in enumerate(claims, 1):
        require(isinstance(pair, dict) and all(isinstance(pair.get(side), dict) for side in ("before", "after")),
                row_id + ": invalid claim pair")
        for side, sentence in (("before", before), ("after", after)):
            claim = pair[side]
            short_quote(claim.get("quote"), sentence, row_id)
            require(type(claim.get("strength")) is int and 1 <= claim["strength"] <= 5
                    and nonempty(claim.get("relation")) and nonempty(claim.get("scope")),
                    row_id + ": invalid claim strength, relation or scope")
        for key in ("strength", "relation", "scope"):
            warning = warn("claim:{}:{}".format(index, key), pair["before"][key], pair["after"][key])
            if warning:
                yield warning


def spelling(form):
    # CJK terms may occur next to other ideographs without word breaks.
    prefix = r"(?<![A-Za-z0-9_])" if re.match(r"[A-Za-z0-9_]", form) else ""
    suffix = r"(?![A-Za-z0-9_])" if re.search(r"[A-Za-z0-9_]$", form) else ""
    return prefix + re.escape(form) + suffix


def terms_audit(terms, changes, row_warnings):
    require(isinstance(terms, list), "terms must be an array")
    ids = {row["id"] for row in changes}
    configurations = []
    for rule in terms:
        require(isinstance(rule, dict) and all(nonempty(rule.get(k)) for k in ("concept", "preferred", "source")),
                "Term rules need concept, preferred and source")
        aliases = rule.get("aliases", [])
        scope = rule.get("scope")
        first = rule.get("first_form", rule["preferred"])
        require(isinstance(aliases, list) and all(map(nonempty, aliases)) and nonempty(first), "Invalid term forms")
        require(scope is None or isinstance(scope, list) and bool(scope)
                and all(nonempty(item) and item in ids for item in scope), "Invalid term scope")
        selected = ids if scope is None else set(scope)
        concept = rule["concept"].strip().casefold()
        for existing, existing_scope in configurations:
            if (concept == existing["concept"].strip().casefold() and selected & existing_scope):
                require(rule["preferred"] == existing["preferred"], "Conflicting preferred form: " + rule["concept"])
        configurations.append((rule, selected))
    results = []
    for number, (rule, selected) in enumerate(configurations, 1):
        preferred = rule["preferred"]
        first = rule.get("first_form", preferred)
        aliases = rule.get("aliases", [])
        ordered = sorted(set([preferred, first, *aliases]), key=lambda form: (-len(form), form))
        pattern = re.compile("|".join(spelling(form) for form in ordered))
        occurrence = None
        for row in changes:
            if row["id"] not in selected:
                continue
            for match in pattern.finditer(row["after"]):
                form = match.group()
                if occurrence is None:
                    occurrence = {"row": row["id"], "location": row["location"], "form": form,
                                  "offset_in_edited_row": match.start()}
                    if form != first:
                        row_warnings[row["id"]].append(warn("term:{}:first".format(number), first, form))
                if form not in (preferred, first):
                    row_warnings[row["id"]].append(warn("term:{}:alias".format(number), preferred, form))
        results.append({"rule": rule, "first_occurrence": occurrence})
    return results


def apply_plan(path, plan):
    source_bytes = path.read_bytes()
    text = decode(source_bytes)
    source_hash = digest(source_bytes)
    require(isinstance(plan, dict) and isinstance(plan.get("rows"), list), "Expected a plan with rows")
    require("sha256" not in plan or plan["sha256"] == source_hash, "Source SHA-256 mismatch")
    require(isinstance(plan.get("style", {}), dict), "style must be an object")
    origin = plan.get("source", path.name)
    require(nonempty(origin), "Missing source name")
    starts = [0] + [match.end() for match in re.finditer(r"\r\n|[\r\n]", text)]
    cursor = 0
    pieces, changes = [], []
    row_warnings, decisions = {}, {}
    for row in plan["rows"]:
        require(isinstance(row, dict), "Invalid plan row")
        row_id = row.get("id")
        require(nonempty(row_id) and row_id not in row_warnings, "Missing or duplicate ID: " + str(row_id))
        before, after, types = row.get("before"), row.get("after"), row.get("types")
        reason, locator = row.get("reason"), row.get("locator")
        require(nonempty(before) and before == before.strip() and isinstance(after, str)
                and nonempty(reason) and nonempty(locator), row_id + ": missing text, reason or locator")
        require(isinstance(types, list) and bool(types) and all(map(nonempty, types)) and "pending" not in types,
                row_id + ": unresolved or invalid type")
        require(not set(types) & {"keep", "layout"} or before == after,
                row_id + ": keep/layout row changed")
        require(nonempty(after) or after == "" and "delete" in types, row_id + ": unauthorized empty edit")
        require("delete" not in types or after == "", row_id + ": a delete row must be empty")
        require(row.get("kind") != "layout" or before == after,
                row_id + ": protected block changed; handle explicit block edits in the native format")
        start = cursor
        while start < len(text) and text[start].isspace():
            start += 1
        require(text.startswith(before, start), row_id + ": skipped text or original sentence mismatch at " + str(start))
        end = start + len(before)
        source_gap = text[cursor:start]
        target_gap = row.get("separator_before", source_gap)
        if "separator_before" in row:
            require(bool(changes) and source_gap in ("", " ") and target_gap in ("", " "),
                    row_id + ": only simple within-paragraph gaps can be changed")
        line = bisect.bisect_right(starts, start)
        location = {"source": origin, "line": line, "column": start - starts[line - 1] + 1,
                    "start": start, "end": end, "locator": locator}
        reviewed = row.get("reviewed", {})
        issue = row.get("issue")
        require(isinstance(reviewed, dict) and all(nonempty(k) and nonempty(v) for k, v in reviewed.items())
                and (issue is None or nonempty(issue)), row_id + ": invalid review/issue")
        row_warnings[row_id] = mechanical(before, after) if before != after else []
        row_warnings[row_id].extend(claim_warnings(row, before, after, row_id))
        decisions[row_id] = reviewed
        changes.append({"id": row_id, "location": location, "before": before, "after": after, "types": types,
                        "reason": reason, "bindings": row.get("bindings", []), "claims": row.get("claims", []),
                        "issue": issue, "source_gap": source_gap, "target_gap": target_gap})
        pieces.extend((target_gap, after))
        cursor = end
    require(not text[cursor:].strip(), "Uncovered source tail at " + str(cursor))
    pieces.append(text[cursor:])
    polished = "".join(pieces).encode("utf-8")
    if source_bytes.startswith(codecs.BOM_UTF8):
        polished = codecs.BOM_UTF8 + polished
    term_results = terms_audit(plan.get("terms", []), changes, row_warnings)
    alerts = []
    for row_id, warnings in row_warnings.items():
        reviewed = decisions[row_id]
        for warning in warnings:
            alerts.append(dict(warning, row=row_id, decision=reviewed.get(warning["key"])))
    issues = [{"row": row["id"], "issue": row["issue"]} for row in changes if row["issue"]]
    audit = {"source_sha256": source_hash, "edited_sha256": digest(polished), "style": plan.get("style", {}),
             "extension": path.suffix, "row_count": len(changes), "terms": term_results, "alerts": alerts,
             "issues": issues, "open_count": len(issues) + sum(alert["decision"] is None for alert in alerts)}
    return polished, changes, audit


def indent(text):
    return "\n".join("    " + line for line in text.splitlines()) or "    [empty]"


def report(changes, audit):
    sections = ["# Sentence-by-sentence review", "",
                "{} source rows · {} open items".format(len(changes), audit["open_count"]), ""]
    for row in changes:
        loc = row["location"]
        sections.extend(["## " + row["id"], "", indent(loc["locator"]), "",
                         "Before", "", indent(row["before"]), "", "After", "", indent(row["after"]), "",
                         ", ".join(row["types"]), "", indent(row["reason"]), ""])
        if row["issue"]:
            sections.extend(["Open issue", "", indent(row["issue"]), ""])
    return "\n".join(sections).encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("plan", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    suffix = args.source.suffix
    require(suffix.lower() not in {".doc", ".docx", ".pdf", ".ppt", ".pptx", ".xlsx", ".odt", ".zip"},
            "Use a verified UTF-8 snapshot for native or binary documents")
    polished, changes, audit = apply_plan(args.source, read_json(args.plan))
    files = {"polished" + suffix: polished, "changes.json": json_bytes(changes),
             "audit.json": json_bytes(audit), "review.md": report(changes, audit)}
    require(all((args.out / name).resolve() not in (args.source.resolve(), args.plan.resolve()) for name in files),
            "Output collides with source or plan")
    publish(args.out, files)
    print("{} source rows; {} open items".format(len(changes), audit["open_count"]))


if __name__ == "__main__":
    raise SystemExit(execute(main))
