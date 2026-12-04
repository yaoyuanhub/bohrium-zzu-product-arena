"""Parse literal BibTeX entities and check their compiled citation bindings."""
from collections import defaultdict
import re

from tex_source import CITES, Review, group, normalized, read


def split_level(text, delimiter):
    values = []
    depth = 0
    quoted = escaped = False
    start = 0
    for index, char in enumerate(text):
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
        elif depth == 0 and char == '"':
            quoted = not quoted
        elif depth == 0 and not quoted and char == delimiter:
            values.append(text[start:index].strip())
            start = index + 1
    values.append(text[start:].strip())
    return values


def entries(path):
    text = read(path)
    pattern = re.compile(r"@(\w+)\s*([({])")
    position = 0
    while hit := pattern.search(text, position):
        start = hit.end()
        delimiter = "}" if hit[2] == "{" else ")"
        depth = 0
        quote = escaped = False
        for end in range(start, len(text)):
            char = text[end]
            if escaped:
                escaped = False
                continue
            if char == "\\":
                escaped = True
            elif char == delimiter and not quote and depth == 0:
                break
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            elif char == '"' and depth == 0:
                quote = not quote
        else:
            raise Review(f"Unclosed bibliography entry in {path} at character {hit.start()}")
        position = end + 1
        category = hit[1].lower()
        if category in ("string", "preamble", "comment"):
            continue
        key, *fields = split_level(text[start:end], ",")
        metadata = {}
        unresolved = []
        for field in fields:
            if "=" not in field:
                continue
            name, value = field.split("=", 1)
            name = name.strip().lower()
            strings = []
            for part in split_level(value, "#"):
                if part.startswith("{") and part.endswith("}") or part.startswith('"') and part.endswith('"'):
                    strings.append(part[1:-1])
                elif part.isdigit():
                    strings.append(part)
                else:
                    unresolved.append(name)
                    break
            else:
                metadata[name] = "".join(strings)
        yield {"key": key, "type": category, "fields": metadata, "unresolved": unresolved,
               "line": text.count("\n", 0, hit.start()) + 1, "raw": text[hit.start():position]}


def collect(root, paths):
    result = defaultdict(list)
    for path in sorted(paths):
        for entry in entries(root / path):
            result[entry["key"]].append(dict(entry, file=path))
    return dict(result)


def keys(item):
    groups = item["args"][:1] if item["type"] == "bibitem" else item["args"]
    return [key.strip() for value in groups for key in value.split(",") if key.strip()]


def field_value(text):
    return normalized(re.sub(r"[{}]", "", text))


def printed_entries(paths):
    result = defaultdict(list)
    for path in paths:
        text = path.read_text(encoding="utf-8", errors="replace")
        classic = list(re.finditer(r"\\bibitem(?:\s*\[[^\]]*\])?\s*\{([^{}]+)\}", text))
        for i, hit in enumerate(classic):
            end = classic[i + 1].start() if i + 1 < len(classic) else len(text)
            result[hit[1]].append(text[hit.end():end])
        for hit in re.finditer(r"\\entry\{([^{}]+)\}\{[^{}]*\}\{[^{}]*\}([\s\S]*?)\\endentry", text):
            result[hit[1]].append(hit[2])
    return dict(result)


def layout_metadata(text):
    """Find fields known to be emitted by a Biber .bbl."""
    fields = {}
    for match in re.finditer(r"\\field\{(title|year|doi)\}(\{)", text):
        try:
            value, _ = group(text, match.start(2))
        except Review:
            continue
        fields[match[1]] = value
    doi = re.search(r"\\verb\{doi\}\s*\\verb\s+(\S+)\s*\\endverb", text)
    if doi:
        fields["doi"] = doi[1]
    return fields


def verify(spec, calls, bib, printed, aux_cites):
    key = spec["key"]
    actual_calls = [call for call in calls if call["type"] in CITES and key in keys(call)]
    entities = bib.get(key, [])
    output = printed.get(key, [])
    result = {"key": key, "type": "citation", "entities": entities, "calls": actual_calls,
              "number": aux_cites.get(key), "status": "unverified"}
    if not actual_calls:
        return dict(result, status="mismatch", reason="Citation call did not load")
    valid_calls = [c for c in actual_calls
                   if (not spec.get("call_file") or c["file"] == spec["call_file"])
                   and (not spec.get("call_contains")
                        or normalized(spec["call_contains"]) in normalized(c["context"]))]
    if not valid_calls:
        return dict(result, status="mismatch", reason="Key does not occur in the requested citation sentence")
    if len(entities) != 1 or len(output) != 1:
        return dict(result, reason="Need one actual database entity and one loaded bibliography entry")
    entity = entities[0]
    for field, expected in spec.get("metadata", {}).items():
        if field not in entity["fields"]:
            return dict(result, reason=f"Could not establish database field {field}")
        if field_value(str(expected)) != field_value(entity["fields"][field]):
            return dict(result, status="mismatch", reason=f"Database entity differs in {field}")
    title = entity["fields"].get("title")
    formatted = field_value(re.sub(r"\\[A-Za-z]+", " ", output[0]))
    if title and field_value(title) not in formatted:
        return dict(result, reason="Loaded bibliography title requires visual comparison")
    layout = layout_metadata(output[0])
    for field, expected in spec.get("metadata", {}).items():
        if field in layout:
            if field_value(layout[field]) != field_value(str(expected)):
                return dict(result, status="mismatch", reason=f"Loaded bibliography entry differs in {field}",
                            printed_entry=output[0], layout_metadata=layout)
        elif field == "year":
            paragraph = formatted.replace(field_value(title), "", 1) if title else formatted
            years = set(re.findall(r"(?<!\d)(?:18|19|20|21)\d{2}(?!\d)", paragraph))
            if str(expected) not in years:
                return dict(result, status="mismatch" if len(years) == 1 else "unverified",
                            reason="Expected year absent from the loaded bibliography entry",
                            printed_entry=output[0], printed_year_candidates=sorted(years))
        elif field == "doi" and field_value(str(expected)) not in formatted:
            reported = re.search(r"\b10\.\d{4,9}/[-._;()/:a-z0-9]+\b", formatted)
            return dict(result, status="mismatch" if reported else "unverified",
                        reason="Expected DOI absent from the loaded bibliography entry",
                        printed_entry=output[0])
    return dict(result, status="match", printed_entry=output[0], layout_metadata=layout,
                note="Read the cited work to establish support for the claim.")
