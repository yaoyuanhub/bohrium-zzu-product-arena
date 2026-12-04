"""Case-specific output assembly and local checks. The harness supplies the answer."""
import copy
import json
import re
import os
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from urllib.parse import unquote


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, data):
    path=Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
    with NamedTemporaryFile("w",dir=path.parent,encoding="utf-8",delete=False) as file:
        tmp=file.name
        try:
            json.dump(data,file,ensure_ascii=False,indent=2,allow_nan=False)
            file.write("\n")
        except BaseException:
            file.close()
            os.unlink(tmp)
            raise
    try:
        os.replace(tmp,path)
    finally:
        Path(tmp).unlink(missing_ok=True)


TYPES={"string","boolean","object","array","number","integer","null"}


def to_schema(spec):
    if isinstance(spec,str):
        return {"type":spec} if spec in TYPES else {}
    if isinstance(spec,list):
        return {"type":"array"}
    if not isinstance(spec,dict):
        return {}
    if ("$schema" in spec or "$ref" in spec or "properties" in spec or
        isinstance(spec.get("type"),(str,list)) or any(k in spec for k in ("oneOf","allOf","anyOf","enum"))):
        return spec
    props={k:to_schema(v) for k,v in spec.items()}
    return {"type":"object","properties":props,"required":list(props)}


def schema_for(contract):
    if isinstance(contract,dict):
        if "properties" in contract or "$schema" in contract or contract.get("type")=="object":
            return to_schema(contract)
        if isinstance(contract.get("result_json"), (dict, list)):
            return schema_for(contract["result_json"])
        for wrapper in ("json_schema","schema"):
            inner=contract.get(wrapper)
            if isinstance(inner,dict) and ("properties" in inner or inner.get("type")=="object"):
                return inner
        for key in ("required_fields","fields","required"):
            if key in contract and isinstance(contract[key],(list,dict)):
                group=contract[key]
                if isinstance(group,dict):
                    return to_schema(group)
                props={}
                for f in group:
                    if isinstance(f,str):
                        props[f]={}
                    elif isinstance(f,dict) and (f.get("name") or f.get("field")):
                        desc={k:v for k,v in f.items() if k in {"type","properties","items","enum"}}
                        if isinstance(f.get("required"),list):
                            desc["required"]=f["required"]
                        props[f.get("name") or f["field"]]=to_schema(desc)
                return {"type":"object","properties":props,"required":list(props)}
        return to_schema(contract)
    if isinstance(contract,list):
        return schema_for({"fields":contract})
    return {"type":"object"}


def empty_fields(schema):
    if schema.get("type")=="object" or "properties" in schema:
        return {k:empty_fields(s) for k,s in schema.get("properties",{}).items()}
    if schema.get("type")=="array":
        return []
    return None


def tokens(path):
    if not isinstance(path,str) or (path and not path.startswith("/")) or re.search(r"~(?![01])",path):
        raise ValueError("invalid JSON Pointer")
    return [token.replace("~1","/").replace("~0","~") for token in path[1:].split("/")] if path else []


def child(doc,key):
    if isinstance(doc,list):
        if not re.fullmatch(r"0|[1-9][0-9]*",key) or int(key)>=len(doc):
            raise ValueError("invalid array index in JSON Pointer")
        return doc[int(key)]
    if not isinstance(doc,dict) or key not in doc:
        raise ValueError(f"unknown JSON Pointer step: {key}")
    return doc[key]


def pointer(doc,path):
    for key in tokens(path):
        doc = child(doc,key)
    return doc


def escaped(key):
    return key.replace("~","~0").replace("/","~1")


def output_file(out,name):
    if not isinstance(name,str) or not name or "\\" in name or ":" in name:
        raise ValueError("artifact must use a relative output path")
    relative = PurePosixPath(name)
    if relative.is_absolute() or any(part in {"",".",".."} for part in name.split("/")):
        raise ValueError("artifact must remain within the output directory")
    out = out.resolve()
    path = (out/relative).resolve()
    if not path.is_relative_to(out) or path==out/"result.json":
        raise ValueError("artifact outside output directory or self-reference")
    if not path.is_file() or not path.stat().st_size:
        raise ValueError(f"artifact is missing or empty: {name}")
    return path


def apply_bindings(result, bindings, out):
    if not isinstance(bindings,list):
        raise ValueError("bindings must be an array")
    used = []
    for binding in bindings:
        field = tokens(binding["field"])
        if not field or field[0]=="case_id" or any(
                field[:len(prior)]==prior or prior[:len(field)]==field for prior in used):
            raise ValueError("duplicate/overlapping binding or protected case_id")
        used.append(field)
        path = output_file(out,binding["file"])
        mode = binding.get("mode","path")
        if mode=="path":
            value = binding["file"]
        elif mode=="text":
            value = path.read_bytes().decode("utf-8")
        elif mode=="json":
            value = pointer(read(path),binding.get("source_pointer",""))
        else:
            raise ValueError("binding mode must be path, text or json")
        parent = result
        for key in field[:-1]:
            parent = child(parent,key)
        key = field[-1]
        if isinstance(parent,list):
            child(parent,key)
            parent[int(key)] = value
        elif isinstance(parent,dict):
            parent[key] = value
        else:
            raise ValueError("binding target has no object or array parent")

def resolve_local_ref(root,ref):
    if not isinstance(ref,str) or not (ref=="#" or ref.startswith("#/")):
        raise ValueError("offline references must use a local JSON Pointer")
    return pointer(root,unquote(ref[1:]))


def validate_local(schema, value, at="", *, root=None, active=frozenset()):
    """Dependency-free checks for ordinary field maps when jsonschema is absent."""
    if isinstance(schema,bool):
        if not schema:
            raise ValueError("rejected by contract at "+at)
        return
    root=schema if root is None else root
    supported={"type","properties","required","additionalProperties","items","enum","const","description","title",
               "$schema","$defs","definitions","$ref","x-evidence-source","format"}
    if set(schema)-supported or schema.get("format") not in (None,"file","path"):
        raise ValueError("Install jsonschema to check advanced contract at "+at)
    if "$ref" in schema:
        key=(id(schema),id(value))
        if key in active:
            raise ValueError("cyclic internal schema reference at "+at)
        active=active|{key}
        validate_local(resolve_local_ref(root,schema["$ref"]),value,at,root=root,active=active)
        if schema.get("$schema",root.get("$schema","")).endswith("draft-07/schema#"):
            return
    kinds={"object":isinstance(value,dict),"array":isinstance(value,list),"boolean":type(value) is bool,
           "integer":type(value) is int,"number":type(value) in (int,float),"string":isinstance(value,str),"null":value is None}
    typ=schema.get("type")
    if typ and not any(kinds.get(t,False) for t in ([typ] if isinstance(typ,str) else typ)):
        raise ValueError("wrong type at "+at)
    def eq(left,right):
        if isinstance(left,bool) or isinstance(right,bool):
            return type(left) is type(right) and left==right
        if isinstance(left,list) and isinstance(right,list):
            return len(left)==len(right) and all(eq(a,b) for a,b in zip(left,right))
        if isinstance(left,dict) and isinstance(right,dict):
            return left.keys()==right.keys() and all(eq(left[key],right[key]) for key in left)
        return left==right

    if "enum" in schema and not any(eq(value,item) for item in schema["enum"]):
        raise ValueError("not an allowed value at "+at)
    if "const" in schema and not eq(value,schema["const"]):
        raise ValueError("does not match const at "+at)
    if isinstance(value,dict):
        props=schema.get("properties",{})
        if set(schema.get("required",[]))-set(value):
            raise ValueError("missing required field at "+at)
        for k,v in value.items():
            sub=props.get(k,schema.get("additionalProperties",True))
            if sub is False:
                raise ValueError("unexpected field "+at+"/"+k)
            if isinstance(sub,dict):
                validate_local(sub,v,at+"/"+k,root=root,active=active)
    if isinstance(value,list) and "items" in schema:
        for i,elem in enumerate(value):
            validate_local(schema["items"],elem,at+"/"+str(i),root=root,active=active)


def reject_remote_refs(schema):
    if isinstance(schema,dict):
        for key,value in schema.items():
            if key in {"$ref","$dynamicRef","$recursiveRef"} and (
                    not isinstance(value,str) or not value.startswith("#")):
                raise ValueError("only internal JSON Schema references are supported")
            if key not in {"const","enum","examples","default"}:
                reject_remote_refs(value)
    elif isinstance(schema,list):
        for value in schema:
            reject_remote_refs(value)


def check_files(schema,value,out,root=None,visited=None):
    if not isinstance(schema,dict):
        return
    root=schema if root is None else root
    visited=set() if visited is None else visited
    key=(id(schema),id(value))
    if key in visited:
        return
    visited.add(key)
    if "$ref" in schema and (schema["$ref"]=="#" or schema["$ref"].startswith("#/")):
        check_files(resolve_local_ref(root,schema["$ref"]),value,out,root,visited)
    if schema.get("format") in {"file","path"}:
        output_file(out,value)
    for branch in schema.get("allOf",[]):
        check_files(branch,value,out,root,visited)
    if isinstance(value,dict):
        props = schema.get("properties",{})
        for key,item in value.items():
            child_schema=props.get(key,schema.get("additionalProperties",{}))
            check_files(child_schema,item,out,root,visited)
    elif isinstance(value,list):
        for item in value:
            check_files(schema.get("items",{}),item,out,root,visited)


def validate_result(schema,result):
    reject_remote_refs(schema)
    check = result.copy()
    if schema.get("additionalProperties") is False and "case_id" not in schema.get("properties",{}):
        # Harbor requires a separate case identifier even for a closed answer shape.
        check.pop("case_id",None)
    try:
        from jsonschema.validators import validator_for
    except ImportError:
        validate_local(schema,check)
    else:
        validator = validator_for(schema)
        validator.check_schema(schema)
        validator(schema).validate(check)
    if set(schema.get("properties",{}))-set(result):
        raise ValueError("missing original output_contract fields")


def verify_measurements(result,citations,checks,cells):
    """Verify explicitly declared verbatim readings against one physical or logical cell."""
    from decimal import Decimal, InvalidOperation
    import unicodedata
    from values import UNIT, name_key

    if not isinstance(checks,list):
        raise ValueError("measurement_checks must be an array")
    for claim in checks:
        value_path,unit_path,key = (claim[name] for name in ("value_field","unit_field","cell_id"))
        cell = cells.get(key)
        if not cell or key not in citations.get(value_path,[]):
            raise ValueError("measurement value requires its cell citation")
        row_name=claim.get("row_label")
        head_name=claim.get("column_heading")
        row_path=claim.get("row_field")
        heading_path=claim.get("heading_field")
        if row_path:
            row_name=pointer(result,row_path)
            if cell.get("row_label") not in citations.get(row_path,[]):
                raise ValueError("measurement row must cite its own row label")
        if heading_path:
            head_name=pointer(result,heading_path)
            if not set(cell.get("column_headers",[])).intersection(citations.get(heading_path,[])):
                raise ValueError("measurement heading must cite its own column header")
        if row_name is not None and (not isinstance(row_name,str) or
                name_key(row_name)!=name_key(cell.get("row_label_text") or "")):
            raise ValueError("measurement row differs from the requested label")
        leaf=cell.get("heading","").rsplit(" / ",1)[-1]
        heading_names={name_key(v) for v in (cell.get("heading",""),leaf,UNIT.sub("",leaf))}
        if head_name is not None and (not isinstance(head_name,str) or name_key(head_name) not in heading_names):
            raise ValueError("measurement column differs from the requested heading")
        reading = cell["measurement"]
        if reading["kind"] not in {"value","upper_inclusive","upper_exclusive","lower_inclusive",
                                  "lower_exclusive","approximate","range","uncertainty"}:
            raise ValueError("measurement cell does not contain a numeric reading")
        if reading["kind"]!="value" and "kind_field" not in claim:
            raise ValueError("a qualified reading requires kind_field")
        if "kind_field" in claim:
            kind = claim["kind_field"]
            if pointer(result,kind)!=reading["kind"] or key not in citations.get(kind,[]):
                raise ValueError("measurement kind differs from the cell qualifier")
        def verify_number(field,printed):
            if not field or key not in citations.get(field,[]):
                raise ValueError("measurement field requires its cell citation")
            value = pointer(result,field)
            same = type(value) is str and value==printed
            if type(value) in (int,float) and "," not in printed:
                try:
                    same = Decimal(str(value))==Decimal(printed.replace("−","-"))
                except InvalidOperation:
                    same = False
            if not same:
                raise ValueError("measurement value differs from the cell")

        verify_number(value_path,reading["value"])
        for suffix in ("error","range_end"):
            if suffix in reading:
                verify_number(claim.get(suffix+"_field"),reading[suffix])
        unit = pointer(result,unit_path)
        sources = cell.get("unit_sources",[])
        related = set(citations.get(unit_path,[]))
        if (cell.get("unit_conflict") or not isinstance(unit,str) or
                not any(item["id"] in related and
                        unicodedata.normalize("NFKC",item["text"])==unicodedata.normalize("NFKC",unit)
                        for item in sources)):
            raise ValueError("measurement unit disagrees with linked unit evidence")


def verify_conversions(result,citations,checks,cells):
    """Check exact multiplicative conversion between compatible, named SI units."""
    from decimal import Decimal, InvalidOperation
    import unicodedata

    if not isinstance(checks,list):
        raise ValueError("conversion_checks must be an array")
    prefixes={"":0,"k":3,"m":-3,"μ":-6,"n":-9}
    bases={"V","A","W","Hz","Pa","s","m","g"}
    units={prefix+base:(base,Decimal(10)**power) for prefix,power in prefixes.items() for base in bases}

    def normalized(unit):
        return unicodedata.normalize("NFKC",unit.strip())

    for item in checks:
        cell=cells.get(item["cell_id"])
        value_field,unit_field=item["value_field"],item["unit_field"]
        if not cell or item["cell_id"] not in citations.get(value_field,[]) or cell.get("unit_conflict"):
            raise ValueError("conversion must cite an unambiguous source cell")
        reading=cell["measurement"]
        if reading["kind"]!="value" or not item.get("basis"):
            raise ValueError("conversion requires a plain source value and a recorded basis")
        source_unit=normalized(item["source_unit"])
        target_unit=normalized(pointer(result,unit_field))
        if str(item["source_value"])!=reading["value"] or source_unit!=normalized(reading.get("unit","")):
            raise ValueError("conversion source value or unit differs from the printed evidence")
        if not any(anchor["id"] in citations.get(unit_field,[]) and normalized(anchor["text"])==source_unit
                   for anchor in cell.get("unit_sources",[])):
            raise ValueError("conversion requires the source unit anchor")
        if source_unit not in units or target_unit not in units or units[source_unit][0]!=units[target_unit][0]:
            raise ValueError("conversion units are outside the supported compatible SI units")
        factor=units[source_unit][1]/units[target_unit][1]
        try:
            claimed=Decimal(str(pointer(result,value_field)))
            supplied_factor=Decimal(str(item["factor"]))
            original=Decimal(reading["value"].replace("−","-"))
        except InvalidOperation as error:
            raise ValueError("conversion requires unambiguous decimal values") from error
        if supplied_factor!=factor or original*factor!=claimed:
            raise ValueError("conversion factor or result disagrees with the source unit and value")


def finalize(case,index,out,review):
    result=copy.deepcopy(review["result"])
    status=review["status"]
    if not isinstance(result,dict) or result.get("case_id")!=case["case_id"] or index["case_id"]!=case["case_id"]:
        raise ValueError("case_id mismatch")
    if review.get("run_id")!=index["run_id"]:
        raise ValueError("review must cite the current evidence run_id")
    if status not in ("success","partial","undetermined","refused"):
        raise ValueError("unknown review status")
    if any(not isinstance(review.get(k),list) for k in ("uncertainty","changes")):
        raise ValueError("uncertainty and changes must be arrays")
    if status!="success" and not review.get("uncertainty"):
        raise ValueError("partial or undetermined result requires reasons")
    apply_bindings(result,review.get("bindings",[]),out)
    schema=schema_for(case.get("output_contract"))
    validate_result(schema,result)
    check_files(schema,result,out)
    files = review.get("files",[])
    if not isinstance(files,list):
        raise ValueError("files must be an array")
    for name in files:
        output_file(out,name)
    sources_by_id={}
    cells={}
    from reflow import evidence_records
    from values import all_cells
    for doc in index["documents"]:
        for entry in doc["pages"]:
            page_data = read(out/entry["file"])
            for table in page_data["tables"]:
                cells.update({cell["id"]:cell for cell in all_cells(table)})
            for record in evidence_records(doc["path"],page_data):
                sources_by_id[record["id"]]=(record["file"],record["physical_page"],record["text"])
    citations=review.get("citations",{})
    if not isinstance(citations,dict):
        raise ValueError("citations must map JSON Pointers to evidence IDs")
    if status=="success" and not citations:
        raise ValueError("successful answer requires evidence")
    for field,sources in citations.items():
        pointer(result,field)
        if (not isinstance(sources,list) or not sources or
                any(not isinstance(source,str) or source not in sources_by_id for source in sources)):
            raise ValueError("missing or unknown evidence for "+field)
    verify_measurements(result,citations,review.get("measurement_checks",[]),cells)
    verify_conversions(result,citations,review.get("conversion_checks",[]),cells)
    quotes=review.get("quotes",[])
    if not isinstance(quotes,list):
        raise ValueError("quotes must be an array")
    for quote in quotes:
        field,source_id=quote["field"],quote["id"]
        if source_id not in citations.get(field,[]):
            raise ValueError("quote must reference a citation for "+field)
        file,page,original=sources_by_id[source_id]
        text=quote["text"]
        if (quote["file"]!=file or type(quote["physical_page"]) is not int or
                quote["physical_page"]!=page or not isinstance(text,str)
                or not text.strip() or not original or text not in original):
            raise ValueError("quote, file or physical page disagrees with evidence "+source_id)
    if status=="success":
        metadata={"case_id","status","sources","evidence","uncertainty","changes","change_records","artifacts","citations","run_status"}
        for key in set(result)-metadata:
            path="/"+key.replace("~","~0").replace("/","~1")
            if not any(p==path or p.startswith(path+"/") for p in citations):
                raise ValueError("missing evidence for answer field "+path)
    aux={k:review[k] for k in ("run_id","status","citations","uncertainty","changes")}
    for key in ("quotes","bindings","files","measurement_checks","conversion_checks"):
        if review.get(key):
            aux[key] = review[key]
    meta=out/"evidence"/("review-"+index["run_id"]+".json")
    write(meta,aux)
    write(out/"result.json",result)
    return result
