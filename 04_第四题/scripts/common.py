"""Deterministic serialization and input/output path guards."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import tempfile


def sha(data):
    return hashlib.sha256(data).hexdigest()


def digest(path):
    with Path(path).open("rb") as stream:
        hasher = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def encode(value, compact=False):
    options = {"sort_keys": True, "separators": (",", ":")} if compact else {"indent": 2}
    return json.dumps(value, ensure_ascii=False, allow_nan=False, **options)


def stable(prefix, value):
    return prefix + sha(encode(value, compact=True).encode())[:24]


def invalid_constant(value):
    raise ValueError("Invalid JSON constant: " + value)


def loads(text):
    return json.loads(text, parse_constant=invalid_constant)


def load(path):
    return loads(Path(path).read_text(encoding="utf-8-sig"))


def atomic(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(text.encode("utf-8"))
        os.replace(temp, path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def save(path, value):
    atomic(path, encode(value) + "\n")


def under(root, relative):
    root = Path(root).resolve()
    name = PurePosixPath(relative)
    if not name.parts or name.is_absolute() or ".." in name.parts or "\\" in relative or ":" in relative:
        raise ValueError(f"Unsafe relative path: {relative}")
    path = root
    for part in name.parts:
        path /= part
        if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
            raise ValueError(f"Linked path: {relative}")
    if not path.resolve().is_relative_to(root):
        raise ValueError(f"Path leaves its root: {relative}")
    return path
