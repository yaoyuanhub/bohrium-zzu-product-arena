"""Shared I/O and exact coordinates for citation-sync."""
import hashlib
import json
import re
from pathlib import Path, PurePosixPath


class Problem(ValueError):
    pass


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Problem(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"), object_pairs_hook=unique)


def dump(path, data):
    Path(path).write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() if hasattr(hashlib, "file_digest") else hashlib.sha256(stream.read()).hexdigest()


def safe_name(value):
    if not isinstance(value, str) or not value or re.search(r'[\\:\x00-\x1f]', value):
        raise Problem(f"Invalid relative path: {value!r}")
    name = PurePosixPath(value)
    if name.is_absolute() or ".." in name.parts or str(name) != value or any(part.endswith((".", " ")) for part in name.parts):
        raise Problem(f"Unsafe relative path: {value!r}")
    return name


def inside(root, value):
    name = safe_name(value)
    root = Path(root).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise Problem(f"Path escapes input: {value}")
    return path


def exact(text, quote, location=None):
    if not isinstance(quote, str) or not quote:
        raise Problem("An exact nonempty quote is required")
    location = location or {}
    prefix = location.get("prefix", "")
    suffix = location.get("suffix", "")
    found = [(m.start(), m.start()+len(quote)) for m in re.finditer(f"(?={re.escape(quote)})", text)
             if text[:m.start()].endswith(prefix) and text[m.start()+len(quote):].startswith(suffix)]
    if "start" in location:
        found = [pair for pair in found if pair[0] == location["start"]]
    occurrence = location.get("occurrence")
    if occurrence is not None:
        if type(occurrence) is not int or not (1 <= occurrence <= len(found)):
            raise Problem(f"Occurrence outside matches: {quote[:90]!r}")
        return found[occurrence - 1]
    if len(found) != 1:
        raise Problem(f"Expected a unique anchor, found {len(found)}: {quote[:90]!r}")
    return found[0]


def pointer(parts):
    return "".join("/" + str(part).replace("~", "~0").replace("/", "~1") for part in parts)


def stable_id(prefix, *values):
    payload = json.dumps(values, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return prefix + "-" + hashlib.sha256(payload).hexdigest()[:24]


def source_id(name, fingerprint):
    return stable_id("src", name, fingerprint)


def norm(value):
    return "".join(c for c in str(value).casefold() if c.isalnum())


def run(main):
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise SystemExit(f"citation-sync: {exc}") from None
