"""Inspect the Skill and an optional release ZIP, then write actual verification records."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import posixpath
import re
import stat
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = "academic-language-polish"
CHALLENGE = "product-arena-02-7051d92d"
FILES = (
    "SKILL.md", "README.md", "requirements.txt",
    "references/hedge-strength.md", "references/register-guide.md",
    "references/terminology-template.md", "examples/polish-examples.md", "src/reproduce.py",
)
LINK = re.compile(r"\[[^\]\n]+\]\(([^()\s]+)\)")
YAML_FIELD = re.compile(r"([a-z][a-z0-9_-]*):[ \t]+(.*)")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def frontmatter(text):
    lines = text.splitlines()
    require(bool(lines) and lines[0] == "---", "SKILL.md: missing opening YAML delimiter")
    try:
        end = lines.index("---", 1)
    except ValueError as error:
        raise ValueError("SKILL.md: missing closing YAML delimiter") from error
    header = {}
    for line in lines[1:end]:
        if not line.strip() or line.startswith("#"):
            continue
        match = YAML_FIELD.fullmatch(line)
        require(match is not None, "SKILL.md: expected a single-line YAML scalar")
        key, value = match.groups()
        value = value.strip()
        require(key not in header and bool(value), "SKILL.md: duplicate or empty field " + key)
        if value[0] == '"':
            value = json.loads(value)
        elif value[0] == "'":
            require(re.fullmatch(r"'(?:[^']|'')*'", value), "SKILL.md: invalid quoted scalar for " + key)
            value = value[1:-1].replace("''", "'")
        else:
            value = re.split(r"\s+#", value, maxsplit=1)[0].strip()
            require(bool(value) and value[0] not in "!&*|>@%#{}[],?\x60:" and ": " not in value
                    and value.casefold() not in {"null", "~", "true", "false", "yes", "no", "on", "off"}
                    and not re.fullmatch(r"[+-]?\d+(?:\.\d+)?", value),
                    "SKILL.md: invalid plain string for " + key)
        require(isinstance(value, str) and bool(value.strip()), "SKILL.md: nonempty text required for " + key)
        header[key] = value
    require(set(header) == {"name", "description"}, "SKILL.md: name and description required")
    require(header["name"] == SKILL, "SKILL.md: unexpected Skill name " + header["name"])
    require(bool("\n".join(lines[end + 1:]).strip()), "SKILL.md: empty editing workflow")


def inventory(root, log):
    result = {}
    for name in FILES:
        path = root / name
        for relative in (PurePosixPath(name), *PurePosixPath(name).parents):
            require(not (root / relative).is_symlink(), "Symbolic link: " + str(relative))
        require(path.is_file(), "Missing required file: " + name)
        blob = path.read_bytes()
        require(0 < len(blob) <= 500_000, "Invalid resource size: " + name)
        try:
            text = blob.decode("utf-8")
        except UnicodeDecodeError as error:
            raise ValueError(name + ": invalid UTF-8 at byte " + str(error.start)) from error
        require("\x00" not in text and bool(text.strip()), "Empty or binary text resource: " + name)
        if name == "SKILL.md":
            frontmatter(text)
        if name.endswith(".md"):
            for target in LINK.findall(text):
                if target.startswith("#") or re.match(r"^https?://", target):
                    continue
                reference = target.split("#", 1)[0]
                relative = PurePosixPath(reference)
                resolved = posixpath.normpath(posixpath.join(posixpath.dirname(name), reference))
                require(not relative.is_absolute() and "\\" not in reference and resolved in FILES,
                        name + ": invalid relative link " + target)
        result[name] = {"bytes": len(blob), "sha256": sha256(blob).hexdigest()}
        log("OK {} ({} bytes)".format(name, len(blob)))
    require(len(result) <= 50 and sum(detail["bytes"] for detail in result.values()) <= 2_000_000,
            "Resource count or total size exceeds the task limit")
    return result


def check_archive(path, expected, log):
    with zipfile.ZipFile(path) as archive:
        names = set()
        for entry in archive.infolist():
            name = entry.orig_filename
            posix, windows = PurePosixPath(name), PureWindowsPath(name)
            require(name and name == entry.filename == posix.as_posix()
                    and not posix.is_absolute() and not windows.drive and not windows.root
                    and "\\" not in name and ".." not in posix.parts and not entry.is_dir(),
                    "Unsafe ZIP entry: " + repr(name))
            require(name not in names, "Duplicate ZIP entry: " + name)
            names.add(name)
            mode = stat.S_IFMT(entry.external_attr >> 16)
            require(mode in (0, stat.S_IFREG), "ZIP entry must be a regular file: " + name)
            require(name in expected and entry.file_size == expected[name]["bytes"],
                    "Unexpected ZIP entry or size: " + name)
        require(names == expected.keys(), "ZIP inventory differs from the Skill")
        corrupt = archive.testzip()
        require(corrupt is None, "ZIP CRC failure: " + str(corrupt))
        for name, record in expected.items():
            require(sha256(archive.read(name)).hexdigest() == record["sha256"], "ZIP bytes differ: " + name)
    log("OK ZIP CRC, paths, file inventory and all {} resource fingerprints".format(len(expected)))


def atomic_write(path, data):
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
            temp = Path(handle.name)
            handle.write(data)
        os.replace(temp, path)
    finally:
        if temp is not None and temp.exists():
            temp.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "results", help="Self-check records directory")
    parser.add_argument("--archive", type=Path, help="Optional frozen ZIP to verify")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    log_path = args.out / "run.log"
    manifest_path = args.out / "skill_manifest.json"
    messages = []

    def log(message):
        messages.append(message)
        print(message)

    log("Started " + datetime.now(timezone.utc).isoformat(timespec="seconds"))
    try:
        files = inventory(ROOT, log)
        if args.archive:
            check_archive(args.archive, files, log)
        manifest = {
            "skill": SKILL,
            "challenge_id": CHALLENGE,
            "files": files,
            "notes": ["Verified UTF-8, YAML, relative links and resource limits.",
                      "Resource verification leaves editorial decisions to the editing Agent."]
        }
        atomic_write(manifest_path, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode())
        log("PASS: wrote " + str(manifest_path))
        return 0
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile) as error:
        log("FAIL: " + str(error))
        return 1
    finally:
        atomic_write(log_path, ("\n".join(messages) + "\n").encode("utf-8"))


if __name__ == "__main__":
    sys.exit(main())
