"""Compare experimental identities in manuscript claims and located source records."""
import csv
import io
import json
import re
from functools import lru_cache

# Keep exact run identifiers separate from domain roles. R-PILOT-2 is an opaque ID.
ID = r"[A-Za-z0-9][A-Za-z0-9_./:-]*[A-Za-z0-9_/-]|[A-Za-z0-9]"
PREFIX = re.compile(r"(?i)(?:\brun(?:[_ -]?id)?|运行(?:编号|号|标识)?)\s*(?:[=:：#]\s*|\s+)(" + ID + r")")
SUFFIX = re.compile(r"(?<![A-Za-z0-9_./-])(" + ID + r")\s*运行")
ROLES = {
    "main": re.compile(r"主实验|正式(?:实验|运行)|(?i:\b(?:main|formal)\s+(?:run|experiment)\b)"),
    "pilot": re.compile(r"先导(?:实验|运行|试验)|预[实试]验|(?i:\bpilot\s+(?:run|experiment|study)\b)")
}
ROLE_VALUES = {"main": "main", "formal": "main", "正式": "main", "主实验": "main",
               "pilot": "pilot", "先导": "pilot", "预实验": "pilot", "先导实验": "pilot"}
QUALIFIER = re.compile(r"尚|待核|待确认|无法|未知|未能|不能|并非|不是|非(?:主实验|正式运行|先导实验)|未确认|未证实|是否|假设|拟用|若|可能|"
                       r"\b(?:not|unknown|uncertain|unconfirmed|whether|might|if|planned)\b", re.I)
TARGET = re.compile(r"(?:表|图)\s*[Ss]?\d+(?:[.-]\d+)*[a-z]?|"
                    r"\b(?:Table|Figure|Fig\.)\s+[Ss]?\d+(?:[.-]\d+)*[a-z]?", re.I)
FIELD = re.compile(r'''(?:^|[\s;,])([A-Za-z_][\w.-]*)\s*[=:]\s*(?:"([^"]*)"|'([^']*)'|([^\s;,]+))''')
RUN_KEYS = {"run", "run_id", "runid"}
ROLE_KEYS = {"role", "run_role", "phase", "stage"}
TARGET_KEYS = {"target", "output_target"}
BAD_STATES = {"started", "running", "queued", "submitted", "failed", "aborted", "cancelled",
              "canceled", "cached", "reused", "planned", "dry-run", "dry_run"}


def draft_roles(text):
    return {role for role, pattern in ROLES.items() if pattern.search(text)}


def draft_runs(text):
    # In "main run measured ..." the ordinary verb is not an ID.
    values = set()
    for pattern in (PREFIX, SUFFIX):
        for match in pattern.finditer(text):
            token = match[1]
            if any(ch.isdigit() or ch.isupper() for ch in token) or re.search(r"[=:：#]", match[0]):
                values.add(token)
    return values


def identity_spans(text):
    """Explicit run/role phrases that ought to be covered by a ledger claim."""
    for pattern in ROLES.values():
        yield from (m.span() for m in pattern.finditer(text))
    for pattern in (PREFIX, SUFFIX):
        for match in pattern.finditer(text):
            if draft_runs(match[0]):
                yield match.span()


def target_name(value):
    return re.sub(r"\s+", "", value).casefold()


def log_fields(line):
    line = re.split(r"(?:^|\s)(?:#|//)", line, maxsplit=1)[0]
    if not re.match(r"^\s*(?:[\w.-]+\s*[=:])", line):
        return []
    return [(m[1], next(v for v in m.groups()[1:] if v is not None)) for m in FIELD.finditer(line)]


class LocatedRecords:
    """Cache record projections per audit and keep CSV rows / JSON objects distinct."""

    def __init__(self, root, decode):
        self.root = root
        self.decode = decode
        self.structured = lru_cache(maxsize=None)(self._structured)
        self.target_index = lru_cache(maxsize=None)(self._target_index)

    def _target_index(self, path):
        """Collect explicit target-to-run mappings in this manifest, including amended rows."""
        def objects(node):
            if isinstance(node, dict):
                yield node.items()
                for obj in node.values():
                    yield from objects(obj)
            elif isinstance(node, list):
                for obj in node:
                    yield from objects(obj)

        ext = path.suffix.lower()
        if ext in {".csv", ".tsv"}:
            rows = iter(self.structured(path))
            headers = next(rows, [])
            groups = (zip(headers, row) for row in rows if len(row) == len(headers))
        elif ext == ".json":
            groups = objects(self.structured(path))
        else:
            groups = (log_fields(line) for line in self.decode(path).splitlines())
        index = {}
        for fields in groups:
            runs, roles, targets, _ = metadata(fields)
            for dimension, labels in (("target", targets), ("role", roles)):
                for label in labels:
                    index.setdefault((dimension, label), set()).update(runs)
        return index

    def _structured(self, path):
        raw = self.decode(path)
        if path.suffix.lower() == ".json":
            def unique_fields(pairs):
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("duplicate JSON field in %s: %s" % (path.name, key))
                    result[key] = value
                return result
            return json.loads(raw, object_pairs_hook=unique_fields)
        reader = csv.reader(io.StringIO(raw, newline=""), delimiter="\t" if path.suffix.lower() == ".tsv" else ",")
        return list(reader)

    def fields(self, source, full_record):
        # evidence.source_row has checked path containment, quote and locator first.
        path = (self.root / source["file"]).resolve()
        loc = source["at"]
        ext = path.suffix.lower()
        identity = (path, loc)
        if ext in {".csv", ".tsv"}:
            match = re.fullmatch(r"R([1-9]\d*)C[1-9]\d*", loc)
            if match:
                rows = self.structured(path)
                row = int(match[1]) - 1
                if 0 < row < len(rows) and len(rows[0]) == len(rows[row]):
                    return (path, ("row", row)), list(zip(rows[0], rows[row]))
            return identity, []
        if ext == ".json":
            if not loc.startswith("J/"):
                return identity, []
            parts = [v.replace("~1", "/").replace("~0", "~") for v in loc[2:].split("/")]
            node = self.structured(path)
            for part in parts[:-1]:
                node = node[int(part)] if isinstance(node, list) else node[part]
            fields = list(node.items()) if isinstance(node, dict) else []
            return (path, ("object", *parts[:-1])), fields
        # Read the complete located line, never the ledger's possibly clipped quotation.
        return identity, log_fields(full_record)


def metadata(fields):
    runs, roles, targets, states = set(), set(), set(), set()
    for name, value in fields:
        if not isinstance(value, (str, int)) or isinstance(value, bool):
            continue
        key = str(name).strip().lower().replace("-", "_")
        val = str(value).strip()
        if not val:
            continue
        if key in RUN_KEYS:
            runs.add(val)
        if key in ROLE_KEYS and val.casefold() in ROLE_VALUES:
            roles.add(ROLE_VALUES[val.casefold()])
        if key in TARGET_KEYS:
            targets.add(target_name(val))
        if key in {"status", "state"}:
            states.add(val.casefold())
    # Some simple logs use the literal run=PILOT / MAIN as their role.
    roles.update(ROLE_VALUES[r.casefold()] for r in runs if r.casefold() in {"pilot", "main"})
    return runs, roles, targets, states


def assess(passage, records, source_refs, contexts, target_ref=None):
    """Return (conflicts, unresolved); verified numerical sources are checked independently."""
    conflicts, pending = [], []
    roles, runs = draft_roles(passage), draft_runs(passage)
    targets = {target_name(m[0]) for m in TARGET.finditer(passage)}
    anchor = metadata(records[target_ref][1]) if target_ref is not None else None
    scope_in_prose = bool(roles or runs or targets)
    for ref in sorted(source_refs):
        location, fields = records[ref]
        source_runs, source_roles, source_targets, states = metadata(fields)
        if not (scope_in_prose or target_ref is not None or source_runs or source_roles):
            continue
        label = "source ref %d: " % (ref + 1)
        if QUALIFIER.search(passage) or max(map(len, (roles, runs, targets))) > 1:
            pending.append(label + "multiple or qualified draft identities; check the wording in context")
            continue
        if max(map(len, (source_runs, source_roles, source_targets))) > 1:
            pending.append(label + "multiple identities in the same source record")
            continue
        if runs and source_runs and runs != source_runs:
            conflicts.append(label + "draft run %s, record run %s" % (sorted(runs), sorted(source_runs)))
            continue
        if roles and source_roles and roles != source_roles:
            conflicts.append(label + "draft role %s, record role %s" % (sorted(roles), sorted(source_roles)))
            continue
        if targets and source_targets and targets != source_targets:
            pending.append(label + "check target labels or aliases against the intended artifact")
            continue
        if states & BAD_STATES:
            pending.append(label + "recorded state %s; locate the original producing step" % sorted(states))
            continue
        if anchor is not None:
            anchor_runs, anchor_roles, anchor_targets, anchor_states = anchor
            if location == records[target_ref][0]:
                pending.append(label + "target and observation point to the same record")
                continue
            if (len(anchor_runs) != 1 or len(anchor_roles) > 1 or len(anchor_targets) > 1
                    or anchor_states & BAD_STATES):
                pending.append(label + "target record does not identify one producing run")
                continue
            if anchor_roles and source_roles and anchor_roles != source_roles:
                conflicts.append(label + "target record role and observation role disagree")
                continue
            # The manifest itself must describe the draft target; matching two logs by ID is insufficient.
            if not scope_in_prose or (targets and targets != anchor_targets) or (roles and roles != anchor_roles):
                pending.append(label + "target record does not establish the named draft target/role")
                continue
            if runs and anchor_runs != runs:
                conflicts.append(label + "target record and draft name different runs")
                continue
            manifest_location, _ = records[target_ref]
            index = contexts.target_index(manifest_location[0])
            selectors = [("target", t) for t in targets]
            if not selectors and not runs:
                selectors = [("role", r) for r in roles]
            if any(len(index.get(key, set())) > 1 for key in selectors):
                pending.append(label + "manifest contains alternative runs for the same target; resolve version/scope")
                continue
            if not source_runs:
                pending.append(label + "observation lacks its producing run")
            elif source_runs != anchor_runs:
                conflicts.append(label + "target run %s, observation run %s" % (sorted(anchor_runs), sorted(source_runs)))
            continue
        if targets and targets == source_targets:
            index = contexts.target_index(location[0])
            if any(len(index.get(("target", t), set())) > 1 for t in targets):
                pending.append(label + "this file assigns the named target to multiple runs")
                continue
        # Many separate observations can all be marked "main". A role alone
        # cannot pick an opaque run for a result without a target mapping.
        role_only = roles and not (runs or targets) and not any(
            run.casefold() in {"main", "pilot"} for run in source_runs)
        if ((roles and not source_roles) or (runs and not source_runs) or (targets and not source_targets)
                or not scope_in_prose or role_only):
            pending.append(label + "locate the target/role and link it to the measured run")
    return conflicts, pending
