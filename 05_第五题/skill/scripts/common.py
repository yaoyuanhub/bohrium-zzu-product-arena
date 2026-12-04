"""Shared UTF-8, JSON Pointer and on-disk primitives."""
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path


class Invalid(ValueError):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_digest(path):
    return digest(Path(path).read_bytes())


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Invalid(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def reject_constant(value):
    raise Invalid(f"non-JSON constant: {value}")


def decode_json(data):
    return json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_keys,
                      parse_constant=reject_constant)


def read_json(path):
    return decode_json(Path(path).read_bytes())


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False)
            + "\n").encode("utf-8")


def atomic_write(path, contents):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(contents)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp_name, path)
    finally:
        Path(temp_name).unlink(missing_ok=True)


def write_json(path, value):
    atomic_write(path, json_bytes(value))


def within(root, name):
    root = Path(root).resolve()
    relative = Path(name)
    path = (root / relative).resolve()
    if relative.is_absolute() or not path.is_relative_to(root):
        raise Invalid(f"path must be inside input directory: {name}")
    return path


def pointer_part(key):
    return str(key).replace("~", "~0").replace("/", "~1")


def pointer_get(value, pointer):
    if pointer == "":
        return value
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise Invalid(f"invalid JSON Pointer: {pointer!r}")
    try:
        for segment in pointer[1:].split("/"):
            if re.search(r"~(?![01])", segment):
                raise KeyError(segment)
            key = segment.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                if not re.fullmatch(r"0|[1-9][0-9]*", key):
                    raise KeyError(key)
                value = value[int(key)]
            else:
                value = value[key]
    except (IndexError, KeyError, TypeError) as error:
        raise Invalid(f"JSON Pointer does not resolve: {pointer}") from error
    return value


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def folded(value):
    return " ".join(value.casefold().split())


def valid_id(value):
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", value))


def unique_quote(raw, quote):
    if not nonempty(quote):
        raise Invalid("quote must be a nonempty string")
    hits = list(re.finditer(r"(?=" + re.escape(quote) + r")", raw))
    if len(hits) == 1:
        begin = hits[0].start()
        return begin, begin + len(quote)
    pieces = re.split(r"(\s+)", quote)
    pattern = "".join(r"\s+" if text.isspace() else re.escape(text) for text in pieces)
    hits = list(re.finditer(r"(?=(" + pattern + r"))", raw))
    if len(hits) != 1:
        raise Invalid("quote is absent" if not hits else "quote occurs more than once")
    return hits[0].span(1)
