"""Provide a geometric PDF view alongside the existing physical-page text."""
from collections import Counter
import re
from tables import CAPTION


LABEL = CAPTION
NUMBERED = re.compile(r"^\s*(?:[IVX]+[.]|\d+(?:[.]\d+)*[.]?|[A-Z][.])\s+([A-Z][^.!?]{3,89})$")


def geometry(path):
    import fitz

    pages = []
    with fitz.open(path) as pdf:
        for page in pdf:
            rect = page.rect
            if page.rotation:
                page.set_rotation(0)
                rect = page.rect
            if rect.width <= 0 or rect.height <= 0:
                pages.append([])
                continue
            rows = []
            for x0, y0, x1, y1, text, ordinal, kind in page.get_text("blocks"):
                if kind != 0 or not text.strip():
                    continue
                bbox = [round(max(0, min(1, float(v))), 6) for v in
                        (x0 / rect.width, y0 / rect.height, x1 / rect.width, y1 / rect.height)]
                if bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
                    continue
                rows.append({"raw_id": ordinal + 1, "bbox": bbox, "text": text})
            pages.append(rows)
    return pages, str(fitz.VersionBind)


def is_margin(row, repeated):
    x0, y0, x1, y1 = row["bbox"]
    value = row["text"].strip()
    key = re.sub(r"\d+", "#", value)
    return (y1 <= .075 or y0 >= .91) and (
        repeated[key] > 1 or bool(re.fullmatch(r"(?:\d{1,8}-)?\d{1,4}", value))
    )


def columns(rows):
    left = [row for row in rows if row["bbox"][2] < .515]
    right = [row for row in rows if row["bbox"][0] > .47]
    left_text = sum(len(row["text"]) for row in left if row["bbox"][2] - row["bbox"][0] > .22)
    right_text = sum(len(row["text"]) for row in right if row["bbox"][2] - row["bbox"][0] > .22)
    return left_text > 350 and right_text > 350


def reading_order(rows):
    ordered = sorted(rows, key=lambda row: (row["bbox"][1], row["bbox"][0], row["raw_id"]))
    if not columns(rows):
        return [(row, "single_or_uncertain") for row in ordered]
    middle = [row for row in ordered if row["bbox"][0] <= .47 and row["bbox"][2] >= .515]
    remaining = [row for row in ordered if row not in middle]
    result = []
    for divider in middle + [None]:
        y = divider["bbox"][1] if divider else float("inf")
        band = [row for row in remaining if row["bbox"][1] < y]
        left = [row for row in band if row["bbox"][2] < .515]
        result.extend((row, "left") for row in left)
        result.extend((row, "right") for row in band if row not in left)
        remaining = [row for row in remaining if row not in band]
        if divider:
            result.append((divider, "spanning"))
    return result


def page_offset(page, text):
    """Map an exact block or uniquely whitespace-aligned block to legacy page offsets."""
    value = text.strip()
    start = page.find(value)
    if start >= 0 and page.find(value, start + 1) < 0:
        return {"start": start, "end": start + len(value), "match": "exact",
                "block_start": len(text) - len(text.lstrip()), "block_end": len(text.rstrip())}
    chunks = re.findall(r"\S+", value)
    if not chunks or len(value) < 25:
        return None
    pattern = r"\s+".join(re.escape(chunk) for chunk in chunks)
    hits = list(re.finditer(pattern, page))
    if len(hits) != 1:
        return None
    return {"start": hits[0].start(), "end": hits[0].end(), "match": "whitespace",
            "block_start": len(text) - len(text.lstrip()), "block_end": len(text.rstrip())}


def add_geometry(path, blocks, page_view, add, section_re):
    raw, version = geometry(path)
    counts = Counter(re.sub(r"\d+", "#", row["text"].strip()) for page in raw for row in page
                     if row["bbox"][3] < .075 or row["bbox"][1] >= .91)
    section = "Front"
    last = None
    known_table = None
    for number, page in enumerate(raw, 1):
        base = blocks.get(f"pdf-page:{number}")
        if base is None:
            continue
        if not page:
            last = None
            continue
        margins = [r for r in page if is_margin(r, counts)]
        body = [r for r in page if r not in margins]
        heading = section
        for row, column in reading_order(body) + [(m, "margin") for m in sorted(margins, key=lambda r: r["bbox"][1])]:
            value = row["text"]
            words, loc = value.strip(), f"pdf-block:{number}:{row['raw_id']}"
            section_match = section_re.fullmatch(words) or NUMBERED.fullmatch(words)
            label = LABEL.match(words)
            kind, flags = "paragraph", []
            if column == "margin":
                kind = "margin"
            elif label:
                kind = "caption"
                if label["kind"].lower() in {"table", "表"}:
                    known_table = (number, label["id"])
                flags.append("verify_figure_or_table_on_original")
            elif section_match and len(words.splitlines()) == 1:
                kind, heading = "heading", section_match[1]
            elif re.search(r"(?mi)^\s*(?:continu(?:ed|ation)|续表)\b", words):
                flags.append("verify_table_continuation")
            elif re.search(r"(?m)\S\s{4,}\S\s{4,}\S", words) and sum(char.isdigit() for char in words) > 8:
                kind = "table"
                flags.append("verify_table_header_on_original")
            if "\ufffd" in words:
                flags.append("symbol_review")
            if column == "single_or_uncertain":
                flags.append("verify_geometry_on_original")
            link = None
            if kind == "paragraph" and last is not None and last[0] == number - 1 and words[:1].islower():
                link = last[1]
                flags.append("possible_page_continuation")
            detail = {}
            if label:
                detail["figure"] = ("table:" if label["kind"].lower() in {"table","表"} else "figure:") + label["id"].lower()
            elif kind == "table" and known_table and number - known_table[0] <= 1:
                detail["figure_hint"] = "table:" + known_table[1].lower()
            if link:
                detail["continuation_from"] = link
            add(blocks, loc, value, heading, kind, flags=flags,
                bbox=row["bbox"], block_id=loc, column=column, physical_page=number,
                printed_label=base["printed_label"], page_offset=page_offset(base["text"], value),
                view="pymupdf-blocks-v1", extractor_version=version, page_view=page_view, **detail)
            if kind == "paragraph":
                last = (number, loc)
        section = heading
