"""Check a case result and its declared local files before delivery."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


def decode(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def external_ref(value):
    if isinstance(value, dict):
        return any((key in ("$ref", "$dynamicRef", "$recursiveRef") and
                    isinstance(val, str) and not val.startswith("#")) or external_ref(val)
                   for key, val in value.items())
    return isinstance(value, list) and any(external_ref(v) for v in value)


def pointer(value, name):
    if not name.startswith("/"):
        raise ValueError("Use a JSON pointer starting with /")
    for part in name[1:].split("/"):
        key = part.replace("~1", "/").replace("~0", "~")
        value = value[int(key)] if isinstance(value, list) else value[key]
    return value


def basic_schema(schema, value, errors, at="$"):
    """Check local scalar types, declared fields and arrays when full validation is unavailable."""
    if not isinstance(schema, dict):
        return
    type_names = {dict: "object", list: "array", str: "string", bool: "boolean",
                  int: "integer", float: "number", type(None): "null"}
    actual = type_names.get(type(value))
    expected = schema.get("type", [])
    allowed = [expected] if isinstance(expected, str) else expected
    if allowed and actual not in allowed and not (actual == "integer" and "number" in allowed):
        errors.append(at + ": wrong type, expected " + str(allowed))
        return
    if "enum" in schema and not any(type(value) is type(x) and value == x for x in schema["enum"]):
        errors.append(at + ": outside allowed enumeration")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(at + ": missing " + key)
        for key, subschema in schema.get("properties", {}).items():
            if key in value:
                basic_schema(subschema, value[key], errors, at + "/" + key)
    elif isinstance(value, list):
        for i, child in enumerate(value):
            basic_schema(schema.get("items", {}), child, errors, at + "/" + str(i))


def inspect_file(path, manual):
    if not path.is_file() or not path.stat().st_size:
        raise ValueError("missing or empty")
    with path.open("rb") as handle:
        first = handle.read(1024)
    ext = path.suffix.lower()
    if ext == ".pdf":
        if b"%PDF-" not in first:
            raise ValueError("invalid PDF header")
        tool = shutil.which("pdfinfo")
        if tool:
            probe = subprocess.run([tool, str(path)], capture_output=True, timeout=20)
            if probe.returncode:
                raise ValueError("PDF parser failed: " + probe.stderr.decode(errors="replace")[:250])
        else:
            manual.append("Open PDF and verify pages: " + path.name)
    elif ext == ".json":
        decode(path)
    elif ext in {".tex", ".ltx", ".bib", ".sty", ".cls"} and b"\0" in first:
        raise ValueError("binary-looking TeX source; check encoding")


def file_hash(path):
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(262144), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("case", type=Path)
    cli.add_argument("result", type=Path)
    cli.add_argument("--artifact", action="append", default=[], metavar="RELATIVE_PATH")
    cli.add_argument("--path-field", action="append", default=[], help="JSON pointer to actual output path or path list")
    cli.add_argument("--build-record", type=Path, help="final build.json")
    cli.add_argument("--final-pdf", help="PDF claimed as the build result, relative to output")
    cli.add_argument("--project", help="delivered project directory relative to output; use with build record")
    cli.add_argument("--facts-report", type=Path, action="append", default=[])
    cli.add_argument("--decision-report", type=Path, help="verified manuscript decisions")
    cli.add_argument("--sources", type=Path, help="originals used by the decision report")
    cli.add_argument("--publish-as", help="atomically rename the checked candidate within its output directory")
    cli.add_argument("--status-field", default="/status")
    cli.add_argument("--complete-status", action="append", help="case-specific value meaning complete")
    cli.add_argument("--report", type=Path, required=True)
    args = cli.parse_args()
    errors, manual, checked = [], [], []
    try:
        case, result = decode(args.case), decode(args.result)
        if not isinstance(result, dict):
            raise ValueError("result must be a JSON object")
        if "case_id" not in case or "case_id" not in result or type(case["case_id"]) is not type(result["case_id"]) or case["case_id"] != result["case_id"]:
            errors.append("case_id missing or differs from input")
        contract = case.get("output_contract")
        schema = isinstance(contract, dict) and (contract.get("type") == "object" or
                                                 "$schema" in contract or "properties" in contract)
        if schema:
            try:
                import jsonschema
            except ImportError:
                basic_schema(contract, result, errors)
                manual.append("Basic fields/types checked; validate remaining JSON Schema constraints manually")
            else:
                if external_ref(contract):
                    basic_schema(contract, result, errors)
                    manual.append("Resolve external schema references against supplied offline resources")
                else:
                    cls = jsonschema.validators.validator_for(contract)
                    cls.check_schema(contract)
                    for error in cls(contract).iter_errors(result):
                        errors.append("{}: {}".format(list(error.absolute_path), error.message))
        elif isinstance(contract, list) and contract and all(isinstance(x, str) for x in contract):
            # Strings are not always field names; treat only simple identifiers as keys.
            if all(x.isidentifier() for x in contract):
                errors.extend("missing field: " + k for k in contract if k not in result)
            manual.append("Use original contract to verify field meaning, types and requested content")
        elif isinstance(contract, dict) and isinstance(contract.get("required_fields"), list):
            for field in contract["required_fields"]:
                if isinstance(field, str) and field not in result:
                    errors.append("missing field: " + field)
            manual.append("Check field meaning and any extra constraints in the case-specific contract")
        else:
            manual.append("Case-specific contract: inspect its actual keys, nesting and output requirements")
        base = args.result.resolve().parent
        names = list(args.artifact)
        for field in args.path_field:
            found = pointer(result, field)
            names.extend(found if isinstance(found, list) else [found])
        if args.final_pdf:
            names.append(args.final_pdf)
        for name in dict.fromkeys(names):
            path = (base / name).resolve()
            try:
                if Path(name).is_absolute() or base not in path.parents:
                    raise ValueError("outside output or absolute path")
                inspect_file(path, manual)
                checked.append(name)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                errors.append(name + ": " + str(exc))
        try:
            status = pointer(result, args.status_field)
        except KeyError:
            status = None
        complete = status in (args.complete_status or ["ok", "completed", "complete", "success"])
        if args.build_record:
            build = decode(args.build_record)
            wrong = [str(row.get("key", "?")) for row in build.get("bindings", [])
                     if row.get("status") == "mismatch"]
            if wrong and complete:
                errors.append("complete status conflicts with binding mismatch: " + ", ".join(wrong))
            if complete and (build["status"] == "failed" or not build.get("converged")):
                errors.append("complete status conflicts with final build record")
            if build.get("status") == "review":
                manual.append("Resolve reported build findings against the final pages or record limits")
            if args.final_pdf and args.final_pdf in checked:
                if file_hash(base / args.final_pdf) != build.get("pdf_sha256"):
                    errors.append("delivered PDF differs from final build")
            if args.project:
                project = (base / args.project).resolve()
                if not (project == base or base in project.parents) or Path(args.project).is_absolute():
                    raise ValueError("project must be inside the output directory")
                files = dict(build.get("source_files", {}))
                files.update((d["file"], d["sha256"]) for d in build.get("external_aux_inputs", []))
                if not files:
                    manual.append("Build lacks a source inventory; verify delivered dependencies")
                for rel, sha in files.items():
                    file = (project / rel).resolve()
                    if project not in file.parents or not file.is_file() or file_hash(file) != sha:
                        errors.append("built source missing or changed: " + rel)
        elif args.final_pdf or args.project:
            manual.append("Supply final build.json to bind delivery to its source and PDF")
        for fact in args.facts_report:
            if not decode(fact)["all_matched"]:
                (errors if complete else manual).append("unresolved required facts: " + fact.name)
        if args.decision_report:
            from manuscript import inside
            decision = decode(args.decision_report)
            problems = []
            if not args.project or not args.sources:
                raise ValueError("decision verification requires --project and --sources")
            project = base if args.project == "." else inside(base, args.project)
            if (decision.get("format") != "manuscript-decisions-1"
                    or decision.get("complete_allowed") is not True or not decision.get("items")
                    or not decision.get("target_hashes") or not decision.get("source_hashes")):
                problems.append("open or unverified manuscript decisions")
            for key, root in (("target_hashes", project), ("source_hashes", args.sources.resolve())):
                for name, expected in decision.get(key, {}).items():
                    path = inside(root, name)
                    if not path.is_file() or file_hash(path) != expected:
                        problems.append("changed since decision verification: " + name)
            if decision.get("tex_inventory") is not None:
                current = sorted(p.relative_to(project).as_posix() for p in project.rglob("*")
                                 if p.is_file() and p.suffix.lower() in (".tex", ".ltx"))
                if current != decision["tex_inventory"]:
                    problems.append("manuscript file set changed; repeat stale-text check")
            (errors if complete else manual).extend(problems)
        if not names:
            manual.append("No artifact paths supplied for checking")
    except Exception as exc:
        errors.append(str(exc))
    status = "failed" if errors else ("review" if manual else "checked")
    if args.publish_as:
        destination = Path(args.publish_as)
        if destination.name != args.publish_as or destination.suffix.lower() != ".json":
            errors.append("--publish-as must be a plain JSON filename")
            status = "failed"
        elif not errors:
            try:
                os.replace(args.result, args.result.parent / destination)
            except OSError as exc:
                errors.append("Could not publish checked candidate: " + str(exc))
                status = "failed"
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(dict(status=status, errors=errors, manual=manual,
                                          checked_files=checked), ensure_ascii=False, indent=2), encoding="utf-8")
    print(status, args.report)
    return {"checked": 0, "review": 2, "failed": 1}[status]


if __name__ == "__main__":
    sys.exit(main())
