"""Validate a case result and publish the checked candidate with an atomic replace."""
import argparse
from pathlib import Path
import re
from zipfile import BadZipFile, ZipFile

from build import source_paths
from check_facts import input_inventory
from tex_source import atomic_copy, dump, inventory, load, read, sha, within


MISSING = object()
TYPES = {"object": lambda v: type(v) is dict, "array": lambda v: type(v) is list,
         "string": lambda v: type(v) is str, "boolean": lambda v: type(v) is bool,
         "null": lambda v: v is None, "integer": lambda v: type(v) is int or type(v) is float and v.is_integer(),
         "number": lambda v: type(v) in (int, float)}


def pointer(data, path, default=MISSING):
    try:
        if not path:
            return data
        if not path.startswith("/") or re.search(r"~(?![01])", path):
            raise ValueError(f"Invalid JSON Pointer: {path!r}")
        for token in path[1:].split("/"):
            part = token.replace("~1", "/").replace("~0", "~")
            if isinstance(data, dict):
                data = data[part]
            elif isinstance(data, list) and re.fullmatch(r"0|[1-9]\d*", part):
                data = data[int(part)]
            else:
                raise KeyError(part)
        return data
    except (KeyError, IndexError):
        if default is MISSING:
            raise ValueError(f"JSON Pointer not found: {path!r}") from None
        return default


def key_path(key):
    return "/" + str(key).replace("~", "~0").replace("/", "~1")


def same(a, b):
    if type(a) is bool or type(b) is bool:
        return type(a) is type(b) and a == b
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(same(v, b[k]) for k, v in a.items())
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(same(x, y) for x, y in zip(a, b))
    if type(a) in (int, float) and type(b) in (int, float):
        return a == b
    return type(a) is type(b) and a == b


SCHEMA_KEYS = {"type", "properties", "required", "items", "enum", "const", "additionalProperties",
               "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "minLength", "maxLength",
               "minItems", "maxItems", "minProperties", "maxProperties", "pattern", "allOf", "anyOf",
               "oneOf", "title", "description", "default", "examples", "$comment", "$schema", "$defs",
               "definitions", "uniqueItems", "not", "$ref"}


def schema_nodes(schema):
    if isinstance(schema, bool):
        return
    if not isinstance(schema, dict):
        raise ValueError("JSON Schema object or boolean required")
    yield schema
    for key in ("properties", "patternProperties", "$defs", "definitions", "dependentSchemas"):
        for child in schema.get(key, {}).values():
            yield from schema_nodes(child)
    for key in ("allOf", "anyOf", "oneOf", "prefixItems", "items"):
        children = schema.get(key, [])
        children = children if isinstance(children, list) else [children]
        for child in children:
            yield from schema_nodes(child)
    for key in ("additionalProperties", "additionalItems", "unevaluatedProperties", "unevaluatedItems",
                "not", "if", "then", "else", "contains", "propertyNames", "contentSchema"):
        if key in schema:
            yield from schema_nodes(schema[key])


def basic_check(schema, data, root, path, errors, manual, depth=0):
    if depth > 80:
        manual.append(f"{path or '/'}: schema reference recursion needs review")
        return
    if isinstance(schema, bool):
        if not schema:
            errors.append(f"{path or '/'}: forbidden by schema")
        return
    note = path or "/"
    for key in schema.keys() - SCHEMA_KEYS:
        manual.append(f"{note}: install jsonschema to check {key}")
    if "$ref" in schema:
        location = schema["$ref"]
        if location == "#" or location.startswith("#/"):
            try:
                reference = pointer(root, location[1:])
            except ValueError:
                manual.append(f"{note}: unresolved local reference {location!r}")
            else:
                basic_check(reference, data, root, path, errors, manual, depth + 1)
        else:
            manual.append(f"{note}: unsupported local reference {location!r}")
        if len(schema) > 1:
            manual.append(f"{note}: evaluate $ref siblings with the declared schema dialect")
        return
    types = schema.get("type")
    if types:
        types = types if isinstance(types, list) else [types]
        if any(t not in TYPES for t in types):
            raise ValueError(f"Invalid JSON Schema type in {note}")
        if not any(TYPES[t](data) for t in types):
            errors.append(f"{note}: expected type {types}")
            return
    if "const" in schema and not same(schema["const"], data):
        errors.append(f"{note}: does not match const")
    if "enum" in schema and not any(same(v, data) for v in schema["enum"]):
        errors.append(f"{note}: does not match enum")
    for key in ("allOf", "anyOf", "oneOf", "not"):
        if key not in schema:
            continue
        branches = schema[key] if key != "not" else [schema[key]]
        scores, possible = 0, 0
        for child in branches:
            bad, pending = [], []
            basic_check(child, data, root, path, bad, pending, depth+1)
            scores += not bad and not pending
            possible += not bad
            manual.extend(pending)
        capacity = {"allOf": (len(branches), len(branches)), "anyOf": (1, len(branches)),
                    "oneOf": (1, 1), "not": (0, 0)}[key]
        if possible < capacity[0] or scores > capacity[1]:
            errors.append(f"{note}: {key} condition failed")
    if isinstance(data, dict):
        properties = schema.get("properties", {})
        for key in set(schema.get("required", [])).difference(data):
            errors.append(f"{note}: required member {key!r} absent")
        for key, value in data.items():
            basic_check(properties.get(key, schema.get("additionalProperties", True)),
                        value, root, path + key_path(key), errors, manual, depth+1)
    if isinstance(data, list) and "items" in schema:
        items = schema["items"]
        if isinstance(items, list):
            for i, value in enumerate(data):
                basic_check(items[i] if i < len(items) else schema.get("additionalItems", True),
                            value, root, path+f"/{i}", errors, manual, depth+1)
        else:
            for i, value in enumerate(data):
                basic_check(items, value, root, path+f"/{i}", errors, manual, depth+1)
    if isinstance(data, list) and schema.get("uniqueItems"):
        if any(same(v, w) for i, v in enumerate(data) for w in data[:i]):
            errors.append(f"{note}: duplicate array element")
    if isinstance(data, str) and "pattern" in schema and not re.search(schema["pattern"], data):
        errors.append(f"{note}: does not match pattern")
    for typ, suffix in ((str, "Length"), (list, "Items"), (dict, "Properties")):
        if type(data) is typ:
            if len(data) < schema.get("min"+suffix, 0) or len(data) > schema.get("max"+suffix, float("inf")):
                errors.append(f"{note}: {suffix.lower()} is outside case bounds")
    if type(data) in (int, float) and (data < schema.get("minimum", -float("inf"))
            or data > schema.get("maximum", float("inf"))
            or data <= schema.get("exclusiveMinimum", -float("inf"))
            or data >= schema.get("exclusiveMaximum", float("inf"))):
        errors.append(f"{note}: number is outside case bounds")


def validate_contract(contract, result, errors, manual):
    looks_schema = isinstance(contract, bool) or isinstance(contract, dict) and bool(
        contract.keys() & {"$schema", "type", "properties", "required", "$ref", "allOf", "anyOf", "oneOf", "const", "enum"})
    if looks_schema:
        nodes = list(schema_nodes(contract))
        if any(not isinstance(node[key], str) or not node[key].startswith("#")
               for node in nodes for key in ("$ref", "$dynamicRef", "$recursiveRef") if key in node):
            manual.append("Contract has a reference outside the provided local schema. Resolve it using the case materials.")
            basic_check(contract, result, contract, "", errors, manual)
            return
        try:
            from jsonschema import Draft202012Validator
            from jsonschema.validators import validator_for
            from referencing import Registry
        except ImportError:
            basic_check(contract, result, contract, "", errors, manual)
            return
        validator = (validator_for(contract, default=None)
                     if isinstance(contract, dict) and "$schema" in contract else Draft202012Validator)
        if validator is None:
            manual.append("Schema dialect is unavailable. Field checks use the standard-library subset.")
            basic_check(contract, result, contract, "", errors, manual)
            return
        try:
            validator.check_schema(contract)
            instance = validator(contract, registry=Registry())
            for error in instance.iter_errors(result):
                path = "".join(key_path(p) for p in error.absolute_path) or "/"
                errors.append(f"{path}: {error.message}")
        except Exception as exc:
            if "Ref" in type(exc).__name__ or "resolve" in str(exc).lower():
                manual.append(f"Could not resolve a case-local schema reference: {exc}")
            else:
                raise ValueError(f"Invalid case schema: {exc}") from exc
        return
    if isinstance(contract, (dict, list)):
        fields = contract if isinstance(contract, list) else list(contract)
        if not all(isinstance(field, str) for field in fields):
            manual.append("Check the descriptive output requirements in task.md.")
            return
        for key in fields:
            detail = contract[key] if isinstance(contract, dict) else None
            described_type = detail.get("type") if isinstance(detail, dict) else detail
            if isinstance(detail, dict) and detail.get("required") is False and key not in result:
                continue
            if key not in result:
                errors.append(f"Missing contract field: {key}")
            elif isinstance(described_type, str) and described_type in TYPES:
                if not TYPES[described_type](result[key]):
                    errors.append(f"/{key}: expected {described_type}")
            elif detail:
                manual.append(f"/{key}: assess the descriptive requirement in task.md")
        return
    manual.append("Read the original task contract; no machine-readable field definition was supplied.")


def artifact(root, relative):
    path = within(root, relative)
    if not path.is_file():
        raise ValueError(f"Missing artifact: {relative}")
    actual = path.resolve()
    extension = path.suffix.casefold()
    if path.stat().st_size == 0:
        raise ValueError(f"Empty artifact: {relative}")
    with path.open("rb") as handle:
        header = handle.read(8)
    if extension == ".pdf" and not header.startswith(b"%PDF-"):
        raise ValueError(f"Invalid PDF signature: {relative}")
    if extension == ".png" and header != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Invalid PNG signature: {relative}")
    zip_roots = {".docx": "word/document.xml", ".pptx": "ppt/presentation.xml", ".xlsx": "xl/workbook.xml"}
    if extension in zip_roots:
        with ZipFile(path) as z:
            if zip_roots[extension] not in z.namelist() or z.testzip():
                raise ValueError(f"Unreadable Office artifact: {relative}")
    if extension in {".tex", ".ltx", ".bib", ".csv", ".tsv", ".txt", ".md"}:
        read(path)
    elif extension == ".json":
        load(path)
    return actual


def compare_map(root, fingerprints, label, errors):
    for rel, expected in fingerprints.items():
        path = within(root, rel)
        if not path.is_file() or sha(path) != expected:
            errors.append(f"{label} missing or modified: {rel}")


def verify_build(root, source, pdf, project, record, errors, manual, checks):
    data = load(record)
    pdf_path = artifact(root, pdf)
    if pdf_path.suffix.lower() != ".pdf":
        errors.append(f"Expected a PDF artifact: {pdf}")
    if data["status"] == "failed":
        errors.append(f"Build failed for {pdf}")
    elif data["status"] != "ok" or not data.get("converged"):
        manual.append(f"Build needs review: {pdf}")
    if any(row["status"] == "mismatch" for row in data.get("bindings", [])):
        errors.append(f"Semantic binding conflicts in build record for {pdf}")
    elif any(row["status"] != "match" for row in data.get("bindings", [])):
        manual.append(f"Unverified binding in build record for {pdf}")
    if not data.get("pdf") or not data.get("pdf_sha256") or sha(pdf_path) != data["pdf_sha256"]:
        errors.append(f"Final PDF differs from the corresponding build: {pdf}")
    else:
        stored = within(record.resolve().parent, data["pdf"])
        if not stored.is_file() or sha(stored) != data["pdf_sha256"]:
            errors.append(f"Recorded PDF has changed or is missing: {record.name}")
    main = within(project, data["main"]).resolve()
    if source and artifact(root, source) != main:
        errors.append(f"Contract source does not match the built entry for {pdf}")
    files = data["source_files"]
    if data["main"] not in files or not files:
        errors.append(f"Missing main source fingerprint for {pdf}")
    policy = data.get("source_policy", {})
    expected_pdf = policy.get("exclude_pdf", str(Path(data["cwd"]) / (main.stem + ".pdf")).replace("\\", "/"))
    excludes = {expected_pdf}
    if pdf_path.is_relative_to(project):
        excludes.add(pdf_path.relative_to(project).as_posix())
    current = inventory(project, (p for p in source_paths(project, expected_pdf, policy.get("preserve", []),
                                                          policy.get("native_output_name"))
                                  if p.relative_to(project).as_posix() not in excludes))
    compare_map(project, files, f"Build source for {pdf}", errors)
    if extras := set(current) - set(files):
        errors.append(f"Project inputs added since build for {pdf}: {sorted(extras)}")
    checks.append({"pdf": pdf, "source": source, "record": str(record), "main": data["main"],
                   "recipe": data["recipe"], "engine": data["engine"], "sha256": data.get("pdf_sha256")})
    return sha(record), data.get("pdf_sha256"), main


def verify_evidence(args, root, errors, manual, checks):
    for path in [*args.facts_report, *args.decision_report]:
        report = load(path)
        if report.get("status") == "failed":
            errors.append(f"Evidence report failed: {path.name}")
            continue
        if report.get("errors") or any(f["status"] == "mismatch" for f in report.get("facts", [])):
            errors.append(f"Evidence report contains a scientific conflict: {path.name}")
        elif report.get("status") != "checked":
            manual.append(f"Evidence needs review: {path.name}")
        directory = args.sources or report.get("source_root")
        if report.get("source_files"):
            if not directory:
                errors.append(f"Source root missing for {path.name}")
            else:
                directory = Path(directory).resolve(strict=True)
                source_files = report["source_files"]
                compare_map(directory, source_files, "Science source", errors)
                extra = set(input_inventory(directory)) - set(source_files)
                if extra:
                    errors.append(f"Science sources added since verification: {sorted(extra)}")
        document_root = Path(report.get("target_root", root)).resolve()
        if not document_root.is_relative_to(root):
            errors.append(f"Evidence was checked against drafts outside the final delivery: {path.name}")
        else:
            compare_map(document_root, report.get("target_files", {}), "Evidence target", errors)
        if signed := report.get("signed_instruction"):
            candidates = [p for p in args.brief if str(p.resolve()) == signed["path"]]
            brief = (candidates or [Path(signed["path"])])[0]
            if args.brief and not candidates or not brief.is_file() or sha(brief) != signed["sha256"]:
                errors.append("Signed instruction changed or differs from the supplied instruction")
        checks.append({"evidence": path.name, "status": report.get("status")})


def evaluate(args, report, candidate_bytes):
    case, result = load(args.case), load(args.result)
    if not isinstance(result, dict) or not isinstance(case, dict):
        raise ValueError("Case and result must be JSON objects")
    root = args.result.resolve().parent
    errors, manual, checks = (report[k] for k in ("errors", "manual", "checks"))
    if "case_id" not in case or "case_id" not in result or not same(case["case_id"], result["case_id"]):
        errors.append("Result case_id must match the original case")
    validate_contract(case["output_contract"], result, errors, manual)
    status_path = args.status_field if args.status_field.startswith("/") else "/" + args.status_field
    status = pointer(result, status_path, default=None)
    complete, partial = status == args.complete_status, status == args.partial_status
    if status is None:
        manual.append(f"Outcome status needs review at {status_path}")
    elif not complete and not partial:
        manual.append(f"Map the actual completion and partial enums for {status_path}")
    for rel in args.artifact:
        artifact(root, rel)
        checks.append({"artifact": rel})
    values = []
    for field in args.path_field:
        value = pointer(result, field)
        values.append(value)
        if value is not None:
            artifact(root, value)
            checks.append({"pointer": field, "artifact": value})
        elif complete:
            errors.append(f"{field}: an artifact is null in a complete deliverable")
    paired = []
    if args.editions:
        if any((args.build_record, args.final_pdf, args.project)):
            raise ValueError("Use either edition pairs or single-project arguments")
        rows = pointer(result, args.editions)
        if not isinstance(rows, list) or not rows or not args.entry_source or not args.entry_pdf:
            raise ValueError("Edition array and both relative field pointers are required")
        records = dict(args.build_for)
        if len(records) != len(args.build_for):
            errors.append("Duplicate PDF key in --build-for")
        pdfs = set()
        for row in rows:
            source, pdf = pointer(row, args.entry_source), pointer(row, args.entry_pdf)
            source_path = artifact(root, source)
            if pdf is None and partial:
                continue
            canonical_pdf = artifact(root, pdf)
            if canonical_pdf in pdfs:
                errors.append(f"Repeated edition PDF: {pdf}")
            pdfs.add(canonical_pdf)
            if record := records.pop(pdf, None):
                data = load(Path(record))
                parts = Path(data["main"]).parts
                if not parts or source_path.parts[-len(parts):] != parts:
                    errors.append(f"Build main path does not correspond to edition source: {source}")
                    continue
                project = source_path.parents[len(parts)-1]
                paired.append(verify_build(root, source, pdf, project, Path(record), errors, manual, checks))
            else:
                errors.append(f"Missing corresponding build record for {pdf}")
        if records:
            errors.append(f"Unused build record mappings: {sorted(records)}")
    elif args.build_record or args.final_pdf or args.project or args.build_for:
        if args.build_for or not all((args.build_record, args.final_pdf, args.project)):
            raise ValueError("Single-project verification needs --build-record, --project and --final-pdf")
        project = within(root, args.project).resolve()
        sources = [v for v in values if isinstance(v, str) and Path(v).suffix.lower() in {".tex", ".ltx"}
                   and within(root, v).resolve().is_relative_to(project)]
        if len(sources) > 1:
            raise ValueError("More than one case source field in the single-project build")
        if args.final_pdf not in values and any(isinstance(v, str) and v.endswith(".pdf") for v in values):
            errors.append("Requested final PDF differs from the case PDF path")
        paired.append(verify_build(root, sources[0] if sources else None, args.final_pdf,
                                   project, args.build_record, errors, manual, checks))
    for col in (0, 1, 2):
        identities = [p[col] for p in paired if p[col] is not None]
        if len(identities) != len(set(identities)):
            errors.append("Build record, PDF content or main file reused across independent editions")
    verify_evidence(args, root, errors, manual, checks)
    if complete and manual:
        errors.append("Pending verification conflicts with the requested complete status")
    if partial and not checks:
        errors.append("Partial result needs at least one verified available artifact")
    report["status"] = "failed" if errors else "review" if manual or partial else "checked"
    if args.publish_as and not errors and (report["status"] == "checked" or partial):
        target = within(root, args.publish_as)
        if target.parent.resolve() != root or target == args.result.resolve():
            raise ValueError("--publish-as needs a distinct filename beside the candidate")
        if target == args.report.resolve():
            raise ValueError("Validation report must use a different path from the published result")
        if args.result.read_bytes() != candidate_bytes:
            raise ValueError("Candidate changed during verification")
        atomic_copy(candidate_bytes, target)
        report["published"] = target.name


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("--report", required=True, type=Path)
    for name in ("artifact", "path-field"):
        parser.add_argument("--"+name, action="append", default=[])
    for name in ("build-record", "sources"):
        parser.add_argument("--"+name, type=Path)
    for name in ("facts-report", "decision-report", "brief"):
        parser.add_argument("--"+name, type=Path, action="append", default=[])
    for name in ("final-pdf", "project", "editions", "entry-source", "entry-pdf", "publish-as"):
        parser.add_argument("--"+name)
    parser.add_argument("--build-for", nargs=2, action="append", default=[])
    parser.add_argument("--status-field", default="/status")
    parser.add_argument("--complete-status", default="complete")
    parser.add_argument("--partial-status", default="partial")
    args = parser.parse_args()
    report = {"status": "failed", "errors": [], "manual": [], "checks": []}
    if args.report.resolve() in {args.case.resolve(), args.result.resolve()} or (
            args.publish_as and args.report.resolve() == (args.result.resolve().parent / args.publish_as).resolve()):
        parser.error("--report must have its own output path")
    try:
        evaluate(args, report, args.result.read_bytes())
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, BadZipFile) as exc:
        report["errors"].append(str(exc))
        report["status"] = "failed"
    dump(report, args.report)
    return {"failed": 1, "review": 2, "checked": 0}[report["status"]]


if __name__ == "__main__":
    raise SystemExit(cli())
