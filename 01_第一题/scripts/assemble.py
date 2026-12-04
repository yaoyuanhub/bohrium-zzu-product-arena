"""Build source-backed structural candidates and guard automatic finalization."""
import re

from contract import escaped, finalize, output_file, read, resolve_local_ref, schema_for, validate_result, write

STRUCTURES = {"sections":"headings","paragraphs":"body_paragraphs","tables":"tables",
              "table_continuations":"table_continuations","formulas":"formulas",
              "figure_table_index":"figure_table_index","page_numbers":"page_numbers"}
FILES = {"document_markdown":"reading","evidence_index":"index"}
TEXT = {"document_text":"full_text","full_text":"full_text","reading_text":"full_text"}
META = {"case_id","status","run_status","sources","uncertainty","changes","artifacts","citations","evidence"}
SCOPE_PATTERNS = {
    "reading":r"\b(?:document|reading order)\b.*\bmarkdown\b|全文.*(?:阅读顺序|顺读).*markdown",
    "full_text":r"\b(?:plain text|full text|verbatim text|document text|readable text)\b|全文(?:文字|文本)|原文全文",
    "index":r"\bevidence index\b|证据索引",
    "headings":r"\b(?:sections|headings|section headings)\b|章节标题",
    "body_paragraphs":r"\b(?:paragraphs|body paragraphs)\b|正文段落",
    "tables":r"\b(?:tables|table structure)\b|表格结构",
    "table_continuations":r"\b(?:continued tables|table continuations)\b|续表",
    "formulas":r"\b(?:formulas|equations)\b|公式",
    "figure_table_index":r"\bfigure and table index\b|图表索引",
    "page_numbers":r"\b(?:physical and printed )?page numbers\b|页码",
}
FILTER = re.compile(r"\b(?:only|except|excluding|first|last|selected|specific|describing|about|"
                    r"related to|matching|from page|pages?\s+\d+|section\s+\d+|appendix\s+[a-z0-9]+|"
                    r"with (?:missing|at least|more than|less than|values|changes)|"
                    r"convert(?:ed)?|in volts|in millivolts|"
                    r"translate|summarize|compare|interpret|answer|indicate whether)\b|"
                    r"仅|只需|指定|除外|筛选|译|换算|转换|总结|比较|判断|第\s*\d+\s*[章节页]")
COMPLETE = re.compile(r"\b(?:all|full|complete|entire|every)\b|所有|完整|全文|全部")


def references(value):
    if isinstance(value,list):
        for item in value:
            yield from references(item)
    elif isinstance(value,dict):
        for key,item in value.items():
            if key in {"id","number_source","previous","continued_by"} and isinstance(item,str):
                yield item
            elif isinstance(item,(list,dict)):
                yield from references(item)


def project(value,spec,root):
    """Apply a closed object projection when all required keys already exist."""
    if not isinstance(spec,dict):
        return value
    if isinstance(spec.get("$ref"),str) and spec["$ref"].startswith("#/"):
        try:
            target=resolve_local_ref(root,spec["$ref"])
        except ValueError:
            target={}
        spec=target if isinstance(target,dict) and "$ref" not in target else spec
    if isinstance(value,list) and isinstance(spec.get("items"),dict):
        return [project(item,spec["items"],root) for item in value]
    if isinstance(value,dict) and spec.get("additionalProperties") is False and isinstance(spec.get("properties"),dict):
        props = spec["properties"]
        return {key:project(item,props[key],root) for key,item in value.items() if key in props}
    return value


def scope_reason(index,source,explicit,full_pages):
    task = " ".join((index.get("task") or "").casefold().split())
    if not task:
        return "missing task text"
    if FILTER.search(task):
        return "verify the requested subset, transformation, or interpretation in task.md"
    if explicit:
        return None
    if not (COMPLETE.search(task) and re.search(SCOPE_PATTERNS[source],task)):
        return "confirm the field means the complete extracted structure in task.md"
    if not full_pages:
        return "the extraction has fewer pages than the requested complete document"
    return None


def propose(case,index,out,work,automatic):
    schema = schema_for(case.get("output_contract"))
    fields=schema
    if isinstance(schema.get("$ref"),str) and schema["$ref"].startswith("#/"):
        try:
            target=resolve_local_ref(schema,schema["$ref"])
            fields=target if isinstance(target,dict) else schema
        except ValueError:
            pass
    props = fields.get("properties",{})
    result = {"case_id":case["case_id"]}
    citations, missing, problems, uncertain, files = {}, [], [], {}, []
    docs = index["documents"]
    layouts = [read(out/doc["layout"]) for doc in docs]
    page_ids = [read(out/entry["file"])["id"] for doc in docs for entry in doc["pages"]]
    complete = bool(page_ids) and len(docs)==1 and all(
        not doc["issues"] and len(doc["pages"])==len(doc.get("requested_pages",[]))
        and all(p["coverage"]["kind"] in {"native","blank"} and not p["issues"] for p in doc["pages"])
        for doc in docs)
    full_pages = complete and all(len(doc["pages"])==doc.get("page_count") for doc in docs)
    known = set(STRUCTURES.values())|set(FILES.values())|set(TEXT.values())
    for key,spec in props.items():
        if key in META:
            continue
        tag = spec.get("x-evidence-source") if isinstance(spec,dict) else None
        source = tag or STRUCTURES.get(key) or FILES.get(key) or TEXT.get(key)
        if source not in known or not page_ids:
            missing.append(key)
            continue
        kind = "string" if source in {*FILES.values(),*TEXT.values()} else "array"
        expected = spec.get("type") if isinstance(spec,dict) else None
        if expected and expected!=kind and not (isinstance(expected,list) and kind in expected):
            missing.append(key)
            uncertain[key] = f"field type differs from the {kind} evidence source"
            continue
        if source in FILES.values():
            value = index["reading"] if source=="reading" else "evidence/index.json"
            try:
                output_file(out,value)
            except ValueError as error:
                missing.append(key)
                uncertain[key] = str(error)
                continue
            files.append(value)
            ids = page_ids
        elif source in TEXT.values():
            value="\n\n".join("\n".join(line["text"] for line in read(out/entry["file"])["lines"])
                               for doc in docs for entry in doc["pages"])
            ids=page_ids
        else:
            value = [record for layout in layouts for record in layout.get(source,[])]
            ids = list(dict.fromkeys(references(value))) or page_ids
        result[key] = project(value,spec,schema)
        citations["/"+escaped(key)] = ids
        issue = scope_reason(index,source,bool(tag),full_pages)
        if issue:
            uncertain[key] = issue
    if "status" in props:
        result["status"] = "success" if complete and not (missing or uncertain) else "partial"
    if "run_status" in props:
        result["run_status"] = result.get("status","success" if complete and not (missing or uncertain) else "partial")
    work.mkdir(parents=True,exist_ok=True)
    write(work/"extracted.json",{"run_id":index["run_id"],"result":result,"citations":citations})
    try:
        validate_result(schema,result)
    except Exception as error:
        problems.append(getattr(error,"message",str(error)))
    review = {"case_id":case["case_id"],"run_id":index["run_id"],"declared_fields":list(props),
              "direct_fields":[key for key in result if key not in META],"missing_fields":missing,
              "needs_scope_review":list(uncertain),"scope_reasons":uncertain,"shape_errors":problems,
              "manual_fields":sorted(set(missing)|set(uncertain)|(set(props)-set(result))|
                               (set(result)-META if problems else set())),
              "finalized":False,
              "page_issues":[{"file":doc["path"],"doc_issues":doc["issues"],
                              "pages":[{"page":p["number"],"issues":p["issues"],"coverage":p["coverage"]["kind"]}
                                       for p in doc["pages"] if p["issues"] or p["coverage"]["kind"]!="native"]}
                             for doc in docs]}
    if automatic and complete and citations and not (missing or uncertain or problems):
        candidate = {"result":result,"status":"success","run_id":index["run_id"],"citations":citations,
                     "uncertainty":[],"changes":["Mapped task-confirmed structure from current extraction."],"files":files}
        try:
            finalize(case,index,out,candidate)
        except (ValueError,TypeError) as error:
            review["shape_errors"].append(str(error))
        else:
            review["finalized"] = True
    write(work/"contract-review.json",review)
    return review["finalized"]
