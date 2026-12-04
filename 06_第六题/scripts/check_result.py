"""Validate common output-contract forms and inspect explicitly declared artifacts."""
import argparse
import re
import sys
import zipfile
from decimal import Decimal
from pathlib import Path
from xml.etree import ElementTree

from common import decode, execute, json_bytes, nonempty, read_json, require, within

TYPES = {
    "object": lambda value: isinstance(value, dict),
    "array": lambda value: isinstance(value, list),
    "string": lambda value: isinstance(value, str),
    "integer": lambda value: type(value) is int or type(value) is float and value.is_integer(),
    "number": lambda value: type(value) in (int, float),
    "boolean": lambda value: type(value) is bool,
    "null": lambda value: value is None,
}
LIMITS = {
    "minLength": (len, lambda v: isinstance(v, str), lambda v, n: v >= n),
    "maxLength": (len, lambda v: isinstance(v, str), lambda v, n: v <= n),
    "minItems": (len, lambda v: isinstance(v, list), lambda v, n: v >= n),
    "maxItems": (len, lambda v: isinstance(v, list), lambda v, n: v <= n),
    "minProperties": (len, lambda v: isinstance(v, dict), lambda v, n: v >= n),
    "maxProperties": (len, lambda v: isinstance(v, dict), lambda v, n: v <= n),
    "minimum": (lambda v: v, TYPES["number"], lambda v, n: v >= n),
    "maximum": (lambda v: v, TYPES["number"], lambda v, n: v <= n),
    "exclusiveMinimum": (lambda v: v, TYPES["number"], lambda v, n: v > n),
    "exclusiveMaximum": (lambda v: v, TYPES["number"], lambda v, n: v < n),
    "multipleOf": (lambda v: Decimal(str(v)), TYPES["number"],
                   lambda v, n: n > 0 and v % Decimal(str(n)) == 0),
}
META = {"$schema", "$id", "$anchor", "$comment", "title", "description",
        "default", "examples", "deprecated", "readOnly", "writeOnly"}
KEYS = set(LIMITS) | META | {"type", "required", "properties", "additionalProperties", "uniqueItems",
                            "items", "enum", "const", "pattern", "format", "x-file", "file"}
COMPLEX = {"allOf", "oneOf", "anyOf", "not", "if", "then", "else", "$ref", "$defs", "definitions",
           "$dynamicRef", "prefixItems", "dependentRequired", "dependentSchemas", "contains",
           "propertyNames", "patternProperties", "unevaluatedProperties", "unevaluatedItems"}
FILE_FORMATS = {"path", "file", "file-path", "relative-path", "relative-file", "artifact-path"}
PATH_DESCRIPTION = re.compile(r"\brelative (?:file |artifact )?path\b|(?:相对(?:文件|制品|产物)?路径)")


def equal(first, second):
    if TYPES["number"](first) and TYPES["number"](second):
        return first == second
    if type(first) is not type(second):
        return False
    if isinstance(first, list):
        return len(first) == len(second) and all(equal(a, b) for a, b in zip(first, second))
    if isinstance(first, dict):
        return first.keys() == second.keys() and all(equal(value, second[key]) for key, value in first.items())
    return first == second


def field_schema(description):
    if isinstance(description, str):
        if description in TYPES or description == "file":
            description = {"type": description}
        else:
            description = {"description": description}
    if isinstance(description, dict) and description.get("type") == "file":
        description = dict(description, type="string", format="file")
    require(isinstance(description, (dict, bool)), "Invalid field descriptor")
    return description


def from_fields(fields, extras, required_names=None):
    if isinstance(fields, list):
        descriptors = {}
        for field in fields:
            if isinstance(field, str):
                name, description = field, {}
            else:
                require(isinstance(field, dict), "Invalid field entry")
                name = field.get("name", field.get("field", field.get("key")))
                description = {k: v for k, v in field.items() if k not in {"name", "field", "key"}}
            require(nonempty(name) and name not in descriptors, "Missing or duplicate field name")
            descriptors[name] = description
    else:
        require(isinstance(fields, dict), "Fields must be a list or mapping")
        descriptors = fields
    properties, required = {}, []
    for name, description in descriptors.items():
        require(nonempty(name), "Missing field name")
        is_required = required_names is None or name in required_names
        if isinstance(description, dict):
            if isinstance(description.get("required"), bool):
                is_required = description["required"]
                description = {k: v for k, v in description.items() if k != "required"}
            if "optional" in description:
                require(type(description["optional"]) is bool, "optional must be boolean for " + name)
                is_required = not description["optional"]
                description = {k: v for k, v in description.items() if k != "optional"}
        if is_required:
            required.append(name)
        properties[name] = field_schema(description)
    if required_names is not None:
        require(set(required_names) <= properties.keys(), "required_fields names an undefined field")
    return dict({"type": "object", "properties": properties, "required": required}, **extras)


def normalize(contract):
    if isinstance(contract, list):
        return from_fields(contract, {})
    require(isinstance(contract, dict), "Unsupported or missing output_contract")
    if "fields" in contract or "required_fields" in contract:
        extras = {k: v for k, v in contract.items() if k not in {"fields", "required_fields"}}
        if "required_fields" not in contract:
            return from_fields(contract["fields"], extras)
        required = contract["required_fields"]
        if "fields" in contract or "properties" in contract:
            require(isinstance(required, list) and all(nonempty(k) for k in required),
                    "required_fields must list names when a field inventory is present")
            if "fields" in contract:
                return from_fields(contract["fields"], extras, required)
            properties = extras["properties"]
            require(isinstance(properties, dict) and set(required) <= properties.keys(),
                    "required_fields names an undefined property")
            return dict(extras, required=required)
        return from_fields(required, extras)
    schema_markers = {"properties", "additionalProperties", "$schema", "$ref", "allOf", "oneOf", "anyOf"}
    if schema_markers & contract.keys() or isinstance(contract.get("required"), list) or contract.get("type") == "object":
        return contract
    return from_fields(contract, {})


def artifact(path):
    data = path.read_bytes()
    require(bool(data), "Empty artifact")
    suffix = path.suffix.lower()
    if suffix in {".md", ".txt", ".tex", ".csv", ".tsv", ".json", ".html", ".xml", ".svg"}:
        require(bool(decode(data).strip()), "Blank text artifact")
        if suffix == ".json":
            read_json(path)
        if suffix in {".xml", ".svg"}:
            ElementTree.fromstring(data)
    elif suffix in {".docx", ".pptx", ".xlsx", ".zip", ".odt"}:
        main = {".docx": "word/document.xml", ".pptx": "ppt/presentation.xml",
                ".xlsx": "xl/workbook.xml", ".odt": "content.xml"}.get(suffix)
        with zipfile.ZipFile(path) as archive:
            require(archive.testzip() is None, "Invalid ZIP artifact")
            if main:
                ElementTree.fromstring(archive.read(main))
    elif suffix == ".pdf":
        require(data.startswith(b"%PDF-") and b"%%EOF" in data[-2048:], "Invalid PDF signature")
    elif suffix == ".png":
        require(data.startswith(b"\x89PNG\r\n\x1a\n") and data.endswith(b"IEND\xaeB\x60\x82"),
                "Invalid PNG signature")


def pointer(parent, key):
    return parent + "/" + str(key).replace("~", "~0").replace("/", "~1")


class Validator:
    def __init__(self, root, all_properties):
        self.root = root
        self.all_properties = all_properties
        self.errors = []
        self.manual = []
        self.files = []

    def check(self, value, schema, location=""):
        if schema is False:
            self.errors.append([location, "Schema forbids this value"])
            return
        if schema is True:
            return
        require(isinstance(schema, dict), "Invalid schema at " + location)
        for key in sorted(schema.keys() - KEYS):
            kind = "unsupported schema keyword" if key in COMPLEX else "unrecognized contract metadata"
            self.manual.append([pointer(location, key), kind])
        kind = schema.get("type")
        if kind is not None:
            kinds = [kind] if isinstance(kind, str) else kind
            require(isinstance(kinds, list) and bool(kinds) and all(isinstance(k, str) and k in TYPES for k in kinds),
                    "Invalid schema type at " + location)
            if not any(TYPES[k](value) for k in kinds):
                self.errors.append([location, "Expected " + " or ".join(kinds)])
                return
        if "enum" in schema:
            require(isinstance(schema["enum"], list) and bool(schema["enum"]), "Invalid enum")
            if not any(equal(value, item) for item in schema["enum"]):
                self.errors.append([location, "Value is outside enum"])
        if "const" in schema and not equal(value, schema["const"]):
            self.errors.append([location, "Value differs from const"])
        for key in sorted(schema.keys() & LIMITS.keys()):
            measure, applies, valid = LIMITS[key]
            limit = schema[key]
            require(TYPES["number"](limit), "Invalid numeric limit at " + pointer(location, key))
            if applies(value) and not valid(measure(value), limit):
                self.errors.append([location, "Failed " + key])
        if isinstance(value, str) and "pattern" in schema:
            try:
                if not re.search(schema["pattern"], value):
                    self.errors.append([location, "String does not match pattern"])
            except re.error:
                self.manual.append([pointer(location, "pattern"), "Pattern needs a compatible regex engine"])
        if isinstance(value, dict):
            self.object(value, schema, location)
        if isinstance(value, list):
            self.array(value, schema, location)
        file_format = schema.get("format")
        if file_format is not None and file_format not in FILE_FORMATS:
            self.manual.append([pointer(location, "format"), "Format requires checking: " + str(file_format)])
        description = schema.get("description", "")
        if file_format in FILE_FORMATS or schema.get("x-file") is True or schema.get("file") is True or (
            isinstance(value, str) and isinstance(description, str) and PATH_DESCRIPTION.search(description.lower())
        ):
            self.file(value, location)

    def object(self, value, schema, location):
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        extra_schema = schema.get("additionalProperties", True)
        require(isinstance(properties, dict) and isinstance(required, list)
                and all(isinstance(k, str) for k in required), "Invalid object schema at " + location)
        fields = set(required) | (set(properties) if self.all_properties else set())
        for field in sorted(fields - value.keys()):
            self.errors.append([pointer(location, field), "Missing required field"])
        for field, content in value.items():
            target = pointer(location, field)
            if field not in properties and extra_schema is False:
                self.errors.append([target, "Unexpected field in closed object"])
            else:
                self.check(content, properties.get(field, extra_schema), target)

    def array(self, value, schema, location):
        if schema.get("uniqueItems") is True:
            for index, item in enumerate(value):
                if any(equal(item, previous) for previous in value[:index]):
                    self.errors.append([pointer(location, index), "Duplicate array element"])
                    break
        if "items" in schema:
            if isinstance(schema["items"], list):
                self.manual.append([pointer(location, "items"), "Tuple schema requires manual review"])
            else:
                for index, item in enumerate(value):
                    self.check(item, schema["items"], pointer(location, index))

    def file(self, value, location):
        try:
            path = within(self.root, value)
            artifact(path)
            self.files.append([location, value])
        except (OSError, ValueError, KeyError, ElementTree.ParseError, zipfile.BadZipFile) as error:
            self.errors.append([location, "Unreadable or invalid artifact: " + str(error)])


def inspect(case, result, root, all_properties=False):
    require(isinstance(case, dict) and "case_id" in case and "output_contract" in case,
            "Case requires case_id and output_contract")
    require(isinstance(result, dict), "result.json must be an object")
    schema = normalize(case["output_contract"])
    validator = Validator(root, all_properties)
    if "case_id" not in result or not equal(case["case_id"], result["case_id"]):
        validator.errors.append(["/case_id", "Missing or unequal source case_id"])
    properties = schema.get("properties", {})
    # The runtime requires the original case_id even if a closed root omitted it.
    if schema.get("additionalProperties") is False and "case_id" not in properties:
        schema = dict(schema, properties=dict(properties, case_id={}))
    validator.check(result, schema)
    return {"status": "invalid" if validator.errors else "manual_review" if validator.manual else "checked",
            "errors": validator.errors, "manual_review": validator.manual, "files": validator.files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", type=Path)
    parser.add_argument("result", type=Path)
    parser.add_argument("--all-properties", action="store_true")
    args = parser.parse_args()
    findings = inspect(read_json(args.case), read_json(args.result), args.result.parent, args.all_properties)
    sys.stdout.buffer.write(json_bytes(findings))
    return int(findings["status"] != "checked")


if __name__ == "__main__":
    raise SystemExit(execute(main))
