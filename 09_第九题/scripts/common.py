"""Read-only input primitives shared by the command-line tools."""
import argparse
import csv
import io
import json
import re
import stat
import sys
from decimal import Decimal
from pathlib import Path, PurePosixPath

CONTROL = {"case.json", "task.md", "environment/resources.yaml"}
TABLES = {".csv", ".tsv"}
TEXT = TABLES | {".json", ".txt", ".md", ".log", ".yaml", ".yml", ".ini",
                 ".cfg", ".toml", ".py", ".tex", ".rst", ".sh", ".ps1"}
MAX_SCAN = 500_000
COVERAGE = ("procedure", "setup", "parameters", "data_split", "comparisons",
            "reproduction_limits")
NUMBER = r"[+\-−]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+\-−]?\d+)?"
RUN_PATTERN = r"(?i)(?<![\w-])(?:run(?:[_ -]?id)?|actual_run|source_run)\s*(?:[:=]\s*|\s+)([\w.-]+)"
ASSIGNMENT = re.compile(
    r"""(?<![\w./-])([\w][\w.-]*)\s*[:=]\s*("[^"]*"|'[^']*'|[^\s,;|]+"""
    r"(?:[ \t]+(?:ms|us|µs|μs|ns|s|min|h|mm|cm|µm|μm|m|nm|mV|V|µV|μV|Hz|kHz|MHz|%|pp)(?![\w/]))?)")
UNITS = {
    "": ("scalar", "1"), "%": ("percent", "1"), "pp": ("percentage points", "1"),
    "s": ("time", "1"), "ms": ("time", "1e-3"), "us": ("time", "1e-6"),
    "µs": ("time", "1e-6"), "ns": ("time", "1e-9"), "min": ("time", "60"),
    "h": ("time", "3600"), "m": ("length", "1"), "cm": ("length", "1e-2"),
    "mm": ("length", "1e-3"), "µm": ("length", "1e-6"),
    "nm": ("length", "1e-9"), "Hz": ("frequency", "1"),
    "kHz": ("frequency", "1e3"), "MHz": ("frequency", "1e6"),
    "V": ("voltage", "1"), "mV": ("voltage", "1e-3"), "µV": ("voltage", "1e-6"),
}


def read_text(path):
    data = Path(path).read_bytes()
    return data.decode("utf-16" if data.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig")


def text_lines(path):
    with Path(path).open("rb") as stream:
        marker = stream.read(2)
    encoding = "utf-16" if marker in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    with Path(path).open(encoding=encoding) as stream:
        for line in stream:
            yield line.rstrip("\n")


def load(path):
    return parse_json(read_text(path))


class JsonFieldError(ValueError):
    def __init__(self, at, message):
        self.at = at
        super().__init__(message + " at " + at)


def parse_json(text):
    class ObjectPairs(list):
        pass

    def unique(node, at=""):
        if isinstance(node, ObjectPairs):
            result = {}
            for key, value in node:
                child = at + "/" + escape(key)
                if key in result:
                    raise JsonFieldError(child, "duplicate JSON key")
                result[key] = unique(value, child)
            return result
        if isinstance(node, list):
            return [unique(value, at + "/" + str(index)) for index, value in enumerate(node)]
        return node

    def invalid(value):
        raise ValueError("non-finite JSON constant: " + value)

    def finite_float(value):
        result = float(value)
        if result in (float("inf"), -float("inf")):
            raise ValueError("out-of-range JSON number: " + value)
        return result

    return unique(json.loads(text, object_pairs_hook=ObjectPairs,
                             parse_constant=invalid, parse_float=finite_float))


def linked(path):
    info = path.lstat()
    return path.is_symlink() or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def relative(root, name):
    if not isinstance(name, str) or not name or "\\" in name or ":" in name or "\x00" in name:
        raise ValueError("expected a relative POSIX path")
    rel = PurePosixPath(name)
    if rel.is_absolute() or any(p in ("", ".", "..") or p.endswith((" ", "."))
                                for p in name.split("/")):
        raise ValueError("unsafe relative path: " + name)
    root = Path(root)
    if linked(root):
        raise ValueError("linked root")
    root = root.resolve(strict=True)
    candidate = root
    for part in rel.parts:
        candidate = candidate / part
        if linked(candidate):
            raise ValueError("linked path: " + name)
    if not candidate.is_file():
        raise ValueError("not a regular file: " + name)
    resolved = candidate.resolve(strict=True)
    resolved.relative_to(root)
    return resolved


class InputFiles:
    """Validate input locations before assigning control or material roles."""

    def __init__(self, root, excluded=()):
        self.root = Path(root)
        if linked(self.root) or not self.root.is_dir():
            raise ValueError("input root must be a real directory")
        self.root = self.root.resolve(strict=True)
        self.errors = []
        self.controls = set()
        extra = set(excluded)
        for name in sorted(CONTROL | extra):
            try:
                # Strict resolution returns the file's actual spelling on Windows.
                self.controls.add(relative(self.root, name).as_posix())
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as exc:
                if name in extra:
                    self.errors.append({"file": name, "error": str(exc)})

    def classify(self, name):
        path = relative(self.root, name)
        return path, path.as_posix() in self.controls


def inventory(files):
    root = files.root
    items, errors = [], list(files.errors)

    def walk(directory):
        try:
            entries = sorted(directory.iterdir())
        except OSError as exc:
            errors.append({"file": directory.relative_to(root).as_posix(), "error": str(exc)})
            return
        for path in entries:
            name = path.relative_to(root).as_posix()
            try:
                info = path.lstat()
                if linked(path):
                    kind = "link"
                elif stat.S_ISDIR(info.st_mode):
                    walk(path)
                    continue
                elif not stat.S_ISREG(info.st_mode):
                    kind = "special"
                else:
                    actual, control = files.classify(name)
                    with actual.open("rb") as stream:
                        stream.read(1)
                    kind = ("control" if control else
                            "large" if info.st_size > MAX_SCAN else
                            "text" if path.suffix.lower() in TEXT else "native")
                items.append({"file": name, "kind": kind, "bytes": info.st_size})
            except (OSError, ValueError) as exc:
                items.append({"file": name, "kind": "unreadable"})
                errors.append({"file": name, "error": str(exc)})

    walk(root)
    return sorted(items, key=lambda row: row["file"]), sorted(errors, key=lambda row: row["file"])


def rows(path, text=None):
    data = read_text(path) if text is None else text
    delim = "\t" if Path(path).suffix.lower() == ".tsv" else ","
    return list(csv.reader(io.StringIO(data, newline=""), delimiter=delim, strict=True))


def table(path):
    records = rows(path)
    if not records or not records[0] or "" in records[0] or len(set(records[0])) != len(records[0]):
        raise ValueError("table requires nonempty, unique column names")
    header = records[0]
    data = []
    for index, row in enumerate(records[1:], 2):
        if len(row) != len(header):
            raise ValueError("wrong table width at logical row " + str(index))
        data.append((index, dict(zip(header, row))))
    return header, data


def escape(value):
    return str(value).replace("~", "~0").replace("/", "~1")


def pointer_tokens(pointer):
    if pointer == "":
        return []
    if not isinstance(pointer, str) or not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        raise ValueError("invalid JSON Pointer: " + str(pointer))
    return [part.replace("~1", "/").replace("~0", "~") for part in pointer[1:].split("/")]


def pointer_value(value, pointer):
    for token in pointer_tokens(pointer):
        if isinstance(value, list) and re.fullmatch(r"0|[1-9]\d*", token):
            value = value[int(token)]
        elif isinstance(value, dict):
            value = value[token]
        else:
            raise ValueError("pointer cannot traverse value: " + pointer)
    return value


def lexical(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def decimal(value):
    token = str(value).strip().replace("−", "-")
    if not re.fullmatch(NUMBER, token):
        raise ValueError("invalid decimal: " + token)
    number = Decimal(token)
    if abs(number.adjusted()) > 10000:
        raise ValueError("decimal exponent out of range")
    return number


def quantity(value, unit=""):
    unit = unit.strip().replace("μ", "µ")
    if unit not in UNITS:
        raise ValueError("unsupported unit: " + unit)
    dimension, scale = UNITS[unit]
    return dimension, decimal(value) * Decimal(scale)


def scalar_text(raw):
    raw = str(raw).strip().strip("\"'")
    match = re.fullmatch("(" + NUMBER + r")\s*(\S*)", raw)
    return quantity(*match.groups()) if match else None


def assignments(line):
    return {k.lower(): v.strip("\"'") for k, v in ASSIGNMENT.findall(line)}


def emit(data):
    output = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    sys.stdout.buffer.write(output.encode("utf-8"))


def cli(action):
    try:
        data, code = action()
    except (OSError, ValueError, TypeError, KeyError, IndexError, AttributeError, ArithmeticError, csv.Error) as exc:
        data, code = {"status": "invalid_input", "error": str(exc)}, 2
    emit(data)
    return code


def positive(value):
    number = int(value)
    if number < 1:
        raise argparse.ArgumentTypeError("expected a positive integer")
    return number
