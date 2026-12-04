"""Read case locations, identity and source fingerprints."""
from pathlib import Path

from reading_index import sha256
from source_index import read_json


FORMATS = {".pdf", ".xml", ".jats", ".nxml", ".docx", ".html", ".htm", ".md", ".markdown", ".tex", ".txt", ".json"}


def within(root, name):
    path = (root / name).resolve()
    if root.resolve() not in path.parents:
        raise ValueError("expected a local case-relative file: " + str(name))
    return path


def declared_paths(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, list):
        for item in value:
            yield from declared_paths(item)
    elif isinstance(value, dict):
        for field in ("path", "file", "filename", "local_path", "relative_path"):
            if isinstance(value.get(field), str):
                yield value[field]
                return
        for key, item in value.items():
            if Path(key).suffix.lower() in FORMATS:
                yield key
            elif isinstance(item, (dict, list)) or (isinstance(item, str) and Path(item).suffix.lower() in FORMATS):
                yield from declared_paths(item)


def load_case(path, explicit_files=None):
    path = path.resolve()
    root = path.parent
    case = read_json(path)
    if not isinstance(case.get("case_id"), str) or not case["case_id"].strip():
        raise ValueError("case_id must be a nonempty string")
    if "output_contract" not in case:
        raise ValueError("case does not declare output_contract")
    task_name = next((case[k] for k in ("task_path", "task_file", "task")
                      if isinstance(case.get(k), str) and "\n" not in case[k]
                      and Path(case[k]).suffix.lower() in {".md", ".txt"}), "task.md")
    task = within(root, task_name)
    materials = []
    for name in ("materials", "material_files", "input_files", "files", "inputs", "source_files"):
        if name in case:
            materials.extend(within(root, item) for item in declared_paths(case[name]))
    if explicit_files:
        # Explicit paths map bespoke manifests. Preserve declared missing slots
        # unless the agent supplies a local file with that same relative path.
        materials.extend(within(root, item) for item in explicit_files)
    return case, task, list(dict.fromkeys(p for p in materials if p not in {path, task}))


def identity(path, task):
    return {"case_file": str(path.resolve()), "case_sha256": sha256(path),
            "task_file": str(task), "task_sha256": sha256(task)}
