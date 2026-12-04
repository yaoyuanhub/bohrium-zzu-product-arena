"""Compare DOI and HTTP(S) literals and their counts within a segment."""

import re
from collections import Counter


URL = re.compile(r"https?://[^\s<>{}\"“”‘’«»\u0060。，、；：！？）】》〉]+", re.I)
DOI_START = re.compile(r"(?<![A-Za-z0-9])10\.[0-9]{4,9}/")
DOI = re.compile(r"10\.[0-9]{4,9}/[A-Za-z0-9._;()\[\]<>/:+%&=~!\-]+")
DOI_HOST = re.compile(r"https?://(?:dx\.)?doi\.org/", re.I)


def trim(value, protected):
    while value and value not in protected:
        end = value[-1]
        if end in ".,;:!?'":
            value = value[:-1]
        elif end in ")]>" and value.count(end) > value.count({")": "(", "]": "[", ">": "<"}[end]):
            value = value[:-1]
        else:
            break
    return value


def literals(text, protected=()):
    """Yield type, exact literal and source span, counting resolver DOIs once."""
    urls = []
    for match in URL.finditer(text):
        value = trim(match.group(), protected)
        if len(value) <= value.find("://") + 3:
            continue
        start, end = match.start(), match.start() + len(value)
        urls.append((start, end))
        yield "url", value, start, end
        host = DOI_HOST.match(value)
        if host:
            doi = re.split(r"[?#]", value[host.end():], maxsplit=1)[0]
            if DOI.fullmatch(doi):
                yield "doi", doi, start + host.end(), start + host.end() + len(doi)
    for start in DOI_START.finditer(text):
        if any(low <= start.start() < high for low, high in urls):
            continue
        match = DOI.match(text, start.start())
        if match:
            value = trim(match.group(), protected)
            if len(value) > value.find("/") + 1:
                yield "doi", value, start.start(), start.start() + len(value)


def compare(source, target, protected=()):
    before = Counter((kind, value) for kind, value, _, _ in literals(source, protected))
    after = Counter((kind, value) for kind, value, _, _ in literals(target, protected))
    return [{"kind": kind, "value": value, "source_count": before[kind, value],
             "target_count": after[kind, value],
             "missing": max(0, before[kind, value] - after[kind, value]),
             "added": max(0, after[kind, value] - before[kind, value])}
            for kind, value in sorted(before.keys() | after.keys())
            if before[kind, value] != after[kind, value]]
