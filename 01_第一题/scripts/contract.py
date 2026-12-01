"""Case-specific output assembly and local checks. The harness supplies the answer."""
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile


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
    os.replace(tmp,path)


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


def pointer(doc,path):
    if path=="":
        return doc
    if not path.startswith("/"):
        raise ValueError("citation key must be a JSON Pointer")
    for token in path[1:].split("/"):
        k=token.replace("~1","/").replace("~0","~")
        if isinstance(doc,list):
            if not k.isdecimal() or str(int(k))!=k:
                raise ValueError("invalid array index in citation")
            doc=doc[int(k)]
        else:
            doc=doc[k]
    return doc


def validate_local(schema, value, at=""):
    """Dependency-free checks for ordinary field maps when jsonschema is absent."""
    supported={"type","properties","required","additionalProperties","items","enum","description","title","$schema"}
    if set(schema)-supported:
        raise ValueError("Install jsonschema to check advanced contract at "+at)
    kinds={"object":isinstance(value,dict),"array":isinstance(value,list),"boolean":type(value) is bool,
           "integer":type(value) is int,"number":type(value) in (int,float),"string":isinstance(value,str),"null":value is None}
    typ=schema.get("type")
    if typ and not any(kinds.get(t,False) for t in ([typ] if isinstance(typ,str) else typ)):
        raise ValueError("wrong type at "+at)
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("not an allowed value at "+at)
    if isinstance(value,dict):
        props=schema.get("properties",{})
        if set(schema.get("required",[]))-set(value):
            raise ValueError("missing required field at "+at)
        for k,v in value.items():
            sub=props.get(k,schema.get("additionalProperties",True))
            if sub is False:
                raise ValueError("unexpected field "+at+"/"+k)
            if isinstance(sub,dict):
                validate_local(sub,v,at+"/"+k)
    if isinstance(value,list) and "items" in schema:
        for i,elem in enumerate(value):
            validate_local(schema["items"],elem,at+"/"+str(i))


def finalize(case,index,out,review):
    result=review["result"]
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
    schema=schema_for(case.get("output_contract"))
    # The runtime separately requires case_id even when the embedded schema describes only answer fields.
    check=result.copy()
    if schema.get("additionalProperties") is False and "case_id" not in schema.get("properties",{}):
        check.pop("case_id")
    try:
        from jsonschema.validators import validator_for
    except ImportError:
        validate_local(schema,check)
    else:
        validator=validator_for(schema)
        validator.check_schema(schema)
        validator(schema).validate(check)
    if isinstance(schema.get("properties"),dict) and set(schema["properties"])-set(result):
        raise ValueError("missing original output_contract fields")
    ids=set()
    for doc in index["documents"]:
        for entry in doc["pages"]:
            p=read(out/entry["file"])
            ids.add(p["id"])
            ids.update(ln["id"] for ln in p["lines"])
            ids.update(i["id"] for i in p["images"])
            ids.update(b["id"] for b in p.get("blocks",[]))
            ids.update(e["id"] for e in p.get("equations",[]))
            for t in p["tables"]:
                ids.add(t["id"])
                ids.update(c["id"] for c in t["cells"])
    citations=review.get("citations",{})
    if not isinstance(citations,dict):
        raise ValueError("citations must map JSON Pointers to evidence IDs")
    if status=="success" and not citations:
        raise ValueError("successful answer requires evidence")
    for field,sources in citations.items():
        pointer(result,field)
        if not isinstance(sources,list) or not sources or set(sources)-ids:
            raise ValueError("missing or unknown evidence for "+field)
    if status=="success" and "" not in citations:
        metadata={"case_id","status","sources","evidence","uncertainty","changes","change_records","artifacts","citations","run_status"}
        for key in set(result)-metadata:
            path="/"+key.replace("~","~0").replace("/","~1")
            if not any(p==path or p.startswith(path+"/") for p in citations):
                raise ValueError("missing evidence for answer field "+path)
    aux={k:review[k] for k in ("run_id","status","citations","uncertainty","changes")}
    meta=out/"evidence"/("review-"+index["run_id"]+".json")
    write(meta,aux)
    write(out/"result.json",result)
