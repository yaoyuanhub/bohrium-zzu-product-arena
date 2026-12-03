"""Compare the interface exported by two actual TeX builds."""
import json
from pathlib import Path
import re

from tex_source import compact, group, scan


def aux_files(main, folder):
    todo, visited = [main.resolve()], set()
    while todo:
        path = todo.pop()
        if path in visited or folder.resolve() not in path.parents or not path.is_file():
            continue
        visited.add(path)
        raw = path.read_bytes().decode("utf-8", "replace")
        yield path, raw
        todo.extend((folder / p).resolve() for p in re.findall(r"\\@input\{([^}\n]+)\}", raw))


def interface(main_aux, dependencies, project=None):
    exported = {}
    for _, content in aux_files(main_aux, main_aux.parent):
        for label in re.finditer(r"(?m)^\\newlabel\s*\{([^}\r\n]+)\}", content):
            key = label[1]
            if key.endswith("@cref"):
                continue
            payload, _ = group(content, label.end())
            fields, pos = [], 0
            for _ in range(4):
                field, pos = group(payload or "", pos)
                fields.append(compact(field or ""))
            exported.setdefault(key, []).append(dict(zip(("number", "page", "title", "destination"), fields)))
    loaded = sorted({r["file"] for r in dependencies if r.get("project")
                     and r["file"].lower().endswith((".tex", ".ltx"))})
    result = {"labels": sorted(exported), "loaded_tex": loaded, "exported": exported}
    if project:
        objects, calls = {}, {}
        for filename in loaded:
            path = project / filename
            found, refs = scan(path.read_bytes().decode("utf-8", "replace"), filename)
            for source, dest in ((found, objects), (refs, calls)):
                for key, locations in source.items():
                    dest.setdefault(key, []).extend(locations)
        result.update(objects=objects, calls=calls)
    return result


def expectations(specs, result):
    """Agent supplies cues grounded in the material; never infer intent from a label prefix."""
    if not isinstance(specs, list):
        raise ValueError("bindings must be an array")
    findings = []
    for spec in specs:
        key = spec["key"]
        hosts = result["objects"].get(key, [])
        exports = result["exported"].get(key, [])
        calls = result["calls"].get(key, [])
        cue = compact(spec["identity_contains"])
        if not cue:
            raise ValueError("empty identity cue for " + key)
        context = spec.get("call_contains")
        call_matches = [c for c in calls if (not context or context in c["text"])
                        and (not spec.get("call_file") or c["file"] == spec["call_file"])]
        supported = len(hosts) == 1 and len(exports) == 1 and bool(hosts[0]["identity"])
        good = (supported and cue in hosts[0]["identity"] and
                (not spec.get("kind") or spec["kind"] == hosts[0]["kind"]) and
                (not (context or spec.get("call_file")) or bool(call_matches)))
        findings.append({"key": key, "status": "match" if good else ("mismatch" if supported else "review"),
                         "expected": spec, "source_hosts": hosts, "compiled": exports,
                         "matched_calls": call_matches, "observed_calls": calls if not good else []})
    return findings


def call_targets(side):
    # Only compare unambiguous preserved call contexts, independent of line numbers.
    contexts = {}
    for key, calls in side["calls"].items():
        for call in calls:
            text = re.sub(r"\\(?:[a-zA-Z]*ref(?:range)?)\*?\s*\{[^{}]*\}",
                          "<ref>", call["text"], flags=re.I)
            contexts.setdefault((call["file"], text), set()).add(key)
    return contexts


def compare(baseline, after):
    old = json.loads(baseline.read_text(encoding="utf-8-sig"))
    if old.get("status") not in ("ok", "review") or not old.get("converged"):
        return {"needs_review": True, "reason": "Baseline lacks a converged build"}
    before = old.get("interface")
    if before is None:
        pdf = (baseline.parent / old["pdf"]).resolve()
        if baseline.parent.resolve() not in pdf.parents or not pdf.with_suffix(".aux").is_file():
            return {"needs_review": True, "reason": "Baseline auxiliary files unavailable"}
        before = interface(pdf.with_suffix(".aux"), old["dependencies"])
    changes = {}
    for field in ("labels", "loaded_tex"):
        changes[field] = {"removed": sorted(set(before[field]) - set(after[field])),
                          "added": sorted(set(after[field]) - set(before[field]))}
    changes["needs_review"] = any(d["removed"] for d in changes.values())
    if "objects" not in before or "objects" not in after:
        changes["binding_scope"] = "Legacy record; only keys and loaded files compared"
        return changes
    changes["bindings"] = []
    original_calls, edited_calls = call_targets(before), call_targets(after)
    changes["retargeted_calls"] = []
    for file, text in sorted(original_calls.keys() & edited_calls.keys()):
        previous, now = original_calls[file, text], edited_calls[file, text]
        if previous != now:
            changes["retargeted_calls"].append({"file": file, "context": text, "before": sorted(previous),
                                                "after": sorted(now)})
    if changes["retargeted_calls"]:
        changes["needs_review"] = True
    for key in sorted(set(before["labels"]) & set(after["labels"])):
        prior, current = [side["objects"].get(key, []) for side in (before, after)]
        old_aux, new_aux = [side["exported"].get(key, []) for side in (before, after)]
        if len(prior) != 1 or len(current) != 1 or len(old_aux) != 1 or len(new_aux) != 1:
            status = "ambiguous-or-dynamic"
        elif not prior[0]["identity"] or not current[0]["identity"]:
            status = "read-source"
        elif (prior[0]["kind"], prior[0]["identity"]) != (current[0]["kind"], current[0]["identity"]):
            status = "changed-host-or-content"
        elif prior[0]["file"] != current[0]["file"] or prior[0]["section"] != current[0]["section"]:
            status = "relocated"
        elif old_aux[0]["number"] != new_aux[0]["number"]:
            status = "renumbered"
        else:
            continue
        changes["bindings"].append({"key": key, "finding": status, "before": prior, "after": current,
                                    "old_aux": old_aux, "new_aux": new_aux,
                                    "calls": after["calls"].get(key, [])})
        if status != "renumbered":
            changes["needs_review"] = True
    return changes
