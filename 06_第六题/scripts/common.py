"""Shared UTF-8, path and publication primitives."""
import hashlib
import json
import math
import os
import sys
import tempfile
from pathlib import Path, PurePosixPath, PureWindowsPath


def require(condition, message):
    if not condition:
        raise ValueError(message)


def nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def digest(data):
    return hashlib.sha256(data).hexdigest()


def decode(data):
    text = data.decode("utf-8-sig")
    require("\x00" not in text, "NUL in text input")
    return text


def read_json(path):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            require(key not in obj, "Duplicate JSON key: " + key)
            obj[key] = value
        return obj

    def invalid(value):
        raise ValueError("Nonfinite JSON value: " + value)

    def finite(value):
        parsed = float(value)
        require(math.isfinite(parsed), "Nonfinite JSON value: " + value)
        return parsed

    return json.loads(decode(Path(path).read_bytes()), object_pairs_hook=unique,
                      parse_constant=invalid, parse_float=finite)


def json_bytes(value):
    return (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")


def within(root, name):
    require(nonempty(name) and "\x00" not in name, "Missing relative file path")
    posix = PurePosixPath(name.replace("\\", "/"))
    windows = PureWindowsPath(name)
    require(not posix.is_absolute() and not windows.drive and not windows.root
            and ".." not in posix.parts and bool(posix.parts)
            and not any(":" in part for part in posix.parts),
            "Unsafe file path: " + name)
    root = Path(root).resolve()
    path = root.joinpath(*posix.parts).resolve(strict=True)
    require(root in path.parents and path.is_file(), "File outside root or invalid: " + name)
    return path


def publish(directory, files, exclusive=False):
    """Stage all bytes before publishing. Each file replacement is atomic."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".polish-", dir=directory) as staging:
        for name, data in files.items():
            (Path(staging) / name).write_bytes(data)
        for name in files:
            source = Path(staging) / name
            target = directory / name
            if exclusive:
                os.link(source, target)
            else:
                os.replace(source, target)


def execute(main):
    try:
        return main() or 0
    except (OSError, ValueError, TypeError, KeyError) as error:
        print("Error: {}".format(error), file=sys.stderr)
        return 2
