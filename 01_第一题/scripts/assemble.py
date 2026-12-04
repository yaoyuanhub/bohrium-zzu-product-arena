"""Prepare candidate values for explicit structural requests."""
import shutil

from contract import empty_fields, escaped, finalize, read, schema_for, validate_result, write

STRUCTURES = {"sections":"headings", "paragraphs":"body_paragraphs", "tables":"tables",
              "table_continuations":"table_continuations","formulas":"formulas",
              "figure_table_index":"figure_table_index","page_numbers":"page_numbers"}
FILES = {"document_markdown":"reading","evidence_index":"index"}
META = {"case_id","status","run_status","sources","uncertainty","changes","artifacts","citations","evidence"}


def references(value):
    if isinstance(value,list):
        for item in value:
            yield from references(item)
    elif isinstance(value,dict):
        if isinstance(value.get("id"),str):
            yield value["id"]
        for child in value.values():
            if isinstance(child,(list,dict)):
                yield from references(child)


def propose(case,index,out,work,automatic):
    schema = schema_for(case.get("output_contract"))
    props = schema.get("properties",{})
    result = {"case_id":case["case_id"]}
    citations, missing, problems = {}, [], []
    docs = index["documents"]
    layouts = [read(out/doc["layout"]) for doc in docs]
    page_ids = [read(out/entry["file"])["id"] for doc in docs for entry in doc["pages"]]
    complete = bool(page_ids) and len(docs)==1 and all(
        not doc["issues"] and len(doc["pages"])==len(doc.get("requested_pages",[]))
        and all(p["coverage"]["kind"] in {"native","blank"} and not p["issues"] for p in doc["pages"])
        for doc in docs)
    # An explicit schema annotation authorizes a direct all-records projection.
    # Ambiguous natural language scopes are left for the Agent to resolve.
    unconfirmed = []
    for key, spec in props.items():
        if key in META:
            continue
        tag = spec.get("x-evidence-source") if isinstance(spec,dict) else None
        source = tag or STRUCTURES.get(key) or FILES.get(key)
        known = set(STRUCTURES.values())|set(FILES.values())
        if source not in known or not page_ids:
            missing.append(key)
            continue
        if source in FILES.values():
            result[key] = index["reading"] if source=="reading" else "evidence/index.json"
            ids = page_ids
        else:
            result[key] = [record for layout in layouts for record in layout.get(source,[])]
            ids = list(dict.fromkeys(references(result[key]))) or page_ids
        citations["/"+escaped(key)] = ids
        if not tag:
            unconfirmed.append(key)
    if "status" in props:
        result["status"] = "success" if complete and not (missing or unconfirmed) else "partial"
    if "run_status" in props:
        result["run_status"] = result.get("status","success" if complete and not (missing or unconfirmed) else "partial")
    work.mkdir(parents=True,exist_ok=True)
    write(work/"extracted.json",{"run_id":index["run_id"],"result":result,"citations":citations})
    try:
        validate_result(schema,result)
    except (ValueError,TypeError) as exc:
        problems.append(str(exc))
    except Exception as exc:
        problems.append(getattr(exc,"message",str(exc)))
    review = {"case_id":case["case_id"],"run_id":index["run_id"],"declared_fields":list(props),
              "direct_fields":[key for key in result if key not in META],"missing_fields":missing,
              "needs_scope_review":unconfirmed,"shape_errors":problems,"finalized":False,
              "page_issues":[{"file":doc["path"],"doc_issues":doc["issues"],
                              "pages":[{"page":p["number"],"issues":p["issues"],"coverage":p["coverage"]["kind"]}
                                       for p in doc["pages"] if p["issues"] or p["coverage"]["kind"]!="native"]}
                             for doc in docs]}
    if automatic and complete and citations and not (missing or unconfirmed or problems):
        candidate = {"result":result,"status":"success","run_id":index["run_id"],"citations":citations,
                     "uncertainty":[],"changes":["Mapped explicitly declared structure from current extraction."]}
        try:
            finalize(case,index,out,candidate)
        except (ValueError,TypeError) as exc:
            review["shape_errors"].append(str(exc))
        else:
            review["finalized"] = True
    write(work/"contract-review.json",review)
    return review["finalized"]
