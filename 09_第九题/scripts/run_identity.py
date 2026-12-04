"""Compare the run and role named in a claim with original complete records."""
import re

from common import ASSIGNMENT, RUN_PATTERN

ID = re.compile(r"(?<![A-Za-z_\d.-])[Rr]\d+(?![A-Za-z_\d.-])")
ROLES = {"main": r"(?<![\w-])(?:main|primary|production)[ -]+(?:run|experiment)\b|主实验|主运行",
         "pilot": r"(?<![\w-])(?:pilot|preliminary)(?![\w-])|先导|预实验",
         "baseline": r"(?<![\w-])baseline(?![\w-])|基线"}
ROLE_MAP = {"main": "main", "primary": "main", "production": "main", "pilot": "pilot",
            "preliminary": "pilot", "baseline": "baseline", "主实验": "main", "先导": "pilot", "基线": "baseline"}
SCOPES = {"phase": ("phase", "stage"), "group": ("group",), "model": ("model",),
          "version": ("version",), "batch": ("batch",), "split": ("split",),
          "artifact": ("artifact", "artifact_id", "table", "report", "target")}
NON_ACTUAL = re.compile(r"(?i)\b(?:plan\w*|queue\w*|start\w*|launch\w*|fail\w*|abort\w*|"
                        r"cancel\w*|cache\w*|reus\w*|dry[ _-]?run|propos\w*|pending)\b|"
                        r"排队|仅启动|复用|缓存|失败|拟议")
AMBIGUOUS = re.compile(r"(?i)\b(?:not|never|maybe|possibly|candidate|either|former|"
                       r"intended|illustrative|example)\b|可能|候选|疑似|不是|并非|假定|未确认")
RUN_FIELDS = ("run", "run_id", "actual_run", "source_run", "generated_by")


def mentions(text):
    ids = set(ID.findall(text))
    ids.update(re.findall(RUN_PATTERN, text))
    roles = {role for role, pattern in ROLES.items() if re.search(pattern, text, re.I)}
    return ids, roles


def identity(record):
    original = record["context"]
    fields = record.get("fields", {})
    items = list(fields.items()) if fields else [
        (key.lower(), raw.strip("\"'")) for key, raw in ASSIGNMENT.findall(original)]
    scope = {}
    for target, aliases in SCOPES.items():
        values = {str(value) for key, value in items if key.lower() in aliases and value != ""}
        if values:
            scope[target] = sorted(values)
    ids = {str(value) for key, value in items if key.lower() in RUN_FIELDS and value != ""}
    ids.update(re.findall(RUN_PATTERN, original) if not fields else ())
    if not fields:
        ids.update(ID.findall(original))
    roles = {ROLE_MAP.get(str(value).lower(), str(value)) for key, value in items
             if key.lower() in ("role", "experiment_role", "run_role") and value != ""}
    if not roles and not fields:
        _, roles = mentions(original)
    statuses = [str(value) for key, value in items
                if key.lower() in {"state", "status", "action", "event"}]
    state_text = " ".join(statuses) if fields else original
    return {"runs": sorted(ids), "roles": sorted(roles), "scope": scope, "states": statuses,
            "uncertain": bool(NON_ACTUAL.search(state_text) or AMBIGUOUS.search(original))}


def attribution(claim, records, observation_refs):
    errors, manual = [], []
    written_runs, written_roles = mentions(claim["text"])
    expected = claim.get("run_identity", {})
    if not isinstance(expected, dict):
        raise ValueError("run_identity must be an object")
    expected_run = expected.get("run")
    expected_role = expected.get("role")
    if (expected_run and written_runs and expected_run not in written_runs or
            expected_role and written_roles and expected_role not in written_roles):
        errors.append("declared attribution conflicts with the draft")
    if len(written_runs) > 1 or len(written_roles) > 1:
        manual.append("multiple runs or roles in one claim: verify clauses and split claims if possible")
    if AMBIGUOUS.search(claim["text"]) and (written_runs or written_roles or expected):
        manual.append("draft attribution is qualified or negated")
    if not expected_run and len(written_runs) == 1:
        expected_run = next(iter(written_runs))
    if not expected_role and len(written_roles) == 1:
        expected_role = next(iter(written_roles))

    target = claim.get("target_ref")
    if not expected and not written_runs and not written_roles and target is None:
        return errors, manual
    identities = {index: identity(record) for index, record in records.items()}
    selected = expected.get("refs")
    if selected is not None and (not isinstance(selected, list) or not selected):
        raise ValueError("run_identity.refs must be a nonempty list")
    refs = set(selected if selected is not None else observation_refs or (set(records) - {target}))
    refs.update(observation_refs)
    refs.discard(target)
    if target is not None:
        target_info = identities.get(target)
        if target_info and target_info["scope"].get("artifact"):
            if expected.get("artifact") and expected["artifact"] not in target_info["scope"]["artifact"]:
                errors.append("formal registry names a different artifact")
            if len(target_info["runs"]) == 1 and not target_info["uncertain"]:
                registered = target_info["runs"][0]
                if expected_run and expected_run != registered:
                    errors.append("formal artifact identifies a different run: " + registered)
                expected_run = registered
            else:
                manual.append("artifact registry has uncertain or non-unique generation run")
        else:
            manual.append("target_ref needs an independently located formal artifact registration")
    elif expected.get("artifact") or re.search(r"(?i)\btable\s+\d|表\s*\d", claim["text"]):
        manual.append("named table or artifact requires independent registration (target_ref)")
    if not refs:
        manual.append("no original observation record for attribution")
    for ref in sorted(refs):
        info = identities.get(ref)
        label = "source %s" % ref
        if info is None:
            manual.append(label + " needs a mechanically readable observation record")
            continue
        for value, candidates, kind in ((expected_run, info["runs"], "run"),
                                        (expected_role, info["roles"], "role")):
            if not value:
                continue
            if candidates and value not in candidates:
                errors.append(label + " has different " + kind + ": " + ", ".join(candidates))
            elif len(candidates) != 1:
                manual.append(label + " lacks unique " + kind)
        if len(info["runs"]) > 1 or len(info["roles"]) > 1:
            manual.append(label + " contains multiple subjects")
        if info["uncertain"]:
            manual.append(label + " describes qualified, cached or non-executing activity")
        for key in ("phase", "group", "model", "version", "batch", "split"):
            if key in expected:
                values = info["scope"].get(key, [])
                if values and expected[key] not in values:
                    errors.append(label + " has different " + key + ": " + ", ".join(values))
                elif len(values) != 1:
                    manual.append(label + " lacks unique " + key)
    return errors, manual
