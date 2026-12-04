"""Check case ID, declared keys, basic types and declared artifact paths."""
import argparse
import json
import re
from pathlib import Path

def inspect(case, result, root):
    errors, notes = [], []
    if "case_id" not in case or result.get("case_id") != case["case_id"]:
        errors.append("case_id missing or different from input")
    types = {"object":dict,"array":list,"list":list,"string":str,"number":(int,float),"integer":int,"boolean":bool,"null":type(None)}
    def visit(data,spec,at):
        if isinstance(spec,list):
            if all(isinstance(s,str) for s in spec):
                for name in spec:
                    if not isinstance(data,dict) or name not in data:
                        errors.append(at+" missing "+name)
            elif all(isinstance(s,dict) and ("name" in s or "field" in s) for s in spec):
                visit(data,{s.get("name",s.get("field")):s for s in spec},at)
            else:
                notes.append(at+" inspect list constraints manually")
            return
        if isinstance(spec,str):
            spec = {"type":spec}
        if not isinstance(spec,dict):
            notes.append(at+" inspect descriptive rule")
            return
        kind = spec.get("type")
        if isinstance(kind,list):
            choices=[k for k in kind if isinstance(k,str) and k in types and isinstance(data,types[k])
                     and not (k in ("integer","number") and isinstance(data,bool))]
            if not choices:
                errors.append(at+" value does not match allowed types")
                return
            kind=choices[0]
        for rule in ("oneOf","anyOf","allOf","$ref","if","not","patternProperties"):
            if rule in spec:
                notes.append(at+" inspect schema rule "+rule)
        if "enum" in spec and data not in spec["enum"]:
            errors.append(at+" value outside declared enum")
        if "const" in spec and data != spec["const"]:
            errors.append(at+" does not match declared constant")
        if isinstance(data,list) and len(data)<spec.get("minItems",0):
            errors.append(at+" has too few entries")
        if isinstance(data,str) and len(data)<spec.get("minLength",0):
            errors.append(at+" is too short")
        if isinstance(data,str) and "pattern" in spec and not re.search(spec["pattern"],data):
            errors.append(at+" does not match required pattern")
        if isinstance(data,list) and "maxItems" in spec and len(data)>spec["maxItems"]:
            errors.append(at+" has too many entries")
        if isinstance(kind,str) and kind in types and (not isinstance(data,types[kind]) or
                (kind in ("number","integer") and isinstance(data,bool))):
            errors.append(at+" requires "+kind)
            return
        if kind == "path":
            if not isinstance(data,str) or not data:
                errors.append(at+" requires artifact path")
            else:
                target = (root/data).resolve()
                if root.resolve() not in target.parents or not target.is_file():
                    errors.append(at+" artifact missing or outside output")
        if isinstance(kind,str) and kind not in (*types,"path"):
            notes.append(at+" verify descriptive type: "+kind)
        if "properties" in spec or isinstance(spec.get("required"),list):
            if not isinstance(data,dict):
                errors.append(at+" requires object")
                return
            for name in spec.get("required",[]):
                if name not in data:
                    errors.append(at+" missing "+name)
            for name,rule in spec.get("properties",{}).items():
                if name in data:
                    visit(data[name],rule,at+"."+name)
            if spec.get("additionalProperties") is False:
                for name in data.keys()-spec.get("properties",{}).keys():
                    errors.append(at+" undeclared field "+name)
        elif "required_fields" in spec:
            visit(data,spec["required_fields"],at)
        elif "fields" in spec and isinstance(spec["fields"],(list,dict)):
            visit(data,spec["fields"],at)
        elif kind=="array" and "items" in spec:
            for i,entry in enumerate(data):
                visit(entry,spec["items"],at+"["+str(i)+"]")
        elif not kind:
            if not isinstance(data,dict):
                notes.append(at+" inspect prose constraint")
                return
            for name, rule in spec.items():
                if name not in data:
                    errors.append(at+" missing "+name)
                else:
                    visit(data[name],rule,at+"."+name)
    if "output_contract" in case:
        visit(result,case["output_contract"],"result")
    else:
        notes.append("Read task.md for the output contract.")
    return errors,notes

if __name__=="__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("case",type=Path)
    p.add_argument("result",type=Path)
    a = p.parse_args()
    load = lambda f:json.loads(f.read_text(encoding="utf-8-sig"))
    errors,notes = inspect(load(a.case),load(a.result),a.result.parent)
    print(json.dumps({"errors":errors,"manual_checks":notes},ensure_ascii=False))
    raise SystemExit(bool(errors))
