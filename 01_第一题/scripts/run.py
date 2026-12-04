"""CLI for evidence extraction, source rendering and case-specific finalization."""
import argparse
import hashlib
import json
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
import os
import shutil
import subprocess
import sys
import time

from assemble import propose
from contract import empty_fields, finalize, read, schema_for, write
from values import query
from pages import fallback_page, fitz, native_page, poppler_pages, poppler_rotations
from ocr import discover as discover_ocr
from reflow import document_views, evidence_records, object_lookup, passage_matches

VERSION="1.3.0"


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda:f.read(1024*1024),b""):
            h.update(data)
    return h.hexdigest()


def dependency_versions():
    versions = {}
    for name in ("PyMuPDF","pypdf"):
        try:
            versions[name] = version(name)
        except PackageNotFoundError:
            versions[name] = None
    exe = shutil.which("pdftotext")
    if exe:
        try:
            versions["pdftotext"] = digest(Path(exe))
        except OSError:
            versions["pdftotext"] = str(exe)
    return versions


def wanted_pages(expr,n):
    if not expr:
        return range(1,n+1)
    wanted=set()
    for item in expr.split(","):
        first,sep,last=item.partition("-")
        lo=int(first)
        hi=int(last) if sep else lo
        if not 1<=lo<=hi<=n:
            raise ValueError(f"page range {item} outside 1..{n}")
        wanted.update(range(lo,hi+1))
    return sorted(wanted)


def process_document(path,doc,args,out,cache,ocr_plan,deadline,checkpoint):
    engine=args.engine
    resource=None
    errors=[]
    rotations={}
    labels=[]
    if engine in ("auto","native") and fitz:
        try:
            resource=fitz.open(path)
            if resource.needs_pass:
                resource.close()
                raise PermissionError("encrypted PDF requires a supplied password")
            engine="native"
        except PermissionError:
            raise
        except Exception as e:
            errors.append(str(e))
            if engine=="native":
                raise
    if resource is None and engine in ("auto","poppler"):
        try:
            resource=poppler_pages(path,max(1,min(25,int(deadline-time.monotonic()))))
            engine="poppler"
        except Exception as exc:
            errors.append(str(exc))
            if engine=="poppler":
                raise
    if resource is None and engine in ("auto","pypdf"):
        from pypdf import PdfReader
        reader=PdfReader(path)
        if reader.is_encrypted:
            raise PermissionError("encrypted PDF requires a supplied password")
        resource=reader.pages
        engine="pypdf"
        try:
            labels=reader.page_labels
        except (AttributeError,ValueError,KeyError):
            labels=[]
    if resource is None:
        raise RuntimeError("requested engine unavailable")
    doc.update(engine=engine,engine_notes=errors,page_count=len(resource))
    if engine=="poppler":
        renderer=shutil.which("pdftoppm")
        rotations=poppler_rotations(path,len(resource),max(1,min(10,int(deadline-time.monotonic()))))
        if renderer:
            doc["ocr_renderer"]={"program":"pdftoppm","sha256":digest(Path(renderer))}
    if engine=="native":
        doc["embedded_metadata"]={k:v for k,v in (resource.metadata or {}).items() if v}
        doc["bookmarks"]=[dict(level=x[0],title=x[1],physical_page=x[2]) for x in resource.get_toc()]
    try:
        wanted=list(wanted_pages(args.pages,len(resource)))
        doc["requested_pages"]=wanted
        for number in wanted:
            if time.monotonic()>=deadline:
                doc["issues"].append("time budget reached before physical page "+str(number))
                break
            pid=f'{doc["id"]}-p{number}'
            target=f'evidence/{doc["id"]}/p{number:04}.json'
            cached=cache/engine/(pid+".json")
            try:
                cache_hit=cached.is_file()
                if cache_hit:
                    current=read(cached)
                else:
                    if engine=="native":
                        current=native_page(resource[number-1],pid,args.language,ocr_plan,deadline)
                    else:
                        page=resource[number-1]
                        rotation=rotations.get(number) if engine=="poppler" else getattr(page,"rotation",None)
                        label=labels[number-1] if number<=len(labels) else None
                        current=fallback_page(page,number,pid,engine,path,args.language,ocr_plan,deadline,
                                              rotation=rotation,label=label)
                    # Do not cache a page with a transient OCR failure/time limit.
                    if not any(i.get("ocr") in ("failed","time_budget","language_data_missing") or
                               i.get("ocr_attempts") for i in current["images"]):
                        write(cached,current)
                write(out/target,current)
                doc["pages"].append(dict(number=number,file=target,line_count=len(current["lines"]),
                                         coverage=current["coverage"],
                                         table_count=len(current["tables"]),issues=current["issues"],
                                         cache_hit=cache_hit,ocr_backends=sorted({
                                             image["ocr_backend"] for image in current["images"]
                                             if image.get("ocr_backend")})))
            except Exception as exc:
                doc["issues"].append(f"page {number}: {type(exc).__name__}: {exc}")
            checkpoint()
    finally:
        if engine=="native":
            resource.close()


def extract(args):
    case_path=args.case.resolve()
    root=case_path.parent
    case=read(case_path)
    case_id=case["case_id"]
    task=(args.task or root/"task.md").resolve()
    paths=sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower()==".pdf") if not args.pdf else [root/p for p in args.pdf]
    sources=[]
    for p in dict.fromkeys(paths):
        relative = p.absolute().relative_to(root) if p.is_absolute() and p.is_relative_to(root) else None
        rp=p.resolve()
        if relative is None or ".." in relative.parts or not rp.is_relative_to(root) or rp.suffix.lower()!=".pdf":
            raise ValueError("selected PDF must be inside case input directory and have a PDF extension")
        sources.append((rp,relative.as_posix(),digest(rp) if rp.is_file() else None))
    ocr_plan=discover_ocr(fitz,args.language,args.ocr,args.ocr_engine)
    renderer=shutil.which("pdftoppm")
    renderer_sha=digest(Path(renderer)) if renderer and args.engine in {"auto","poppler"} else None
    scripts=sorted(Path(__file__).parent.glob("*.py"))
    spec=dict(version=VERSION,code=hashlib.sha256("".join(digest(p) for p in scripts).encode()).hexdigest(),
              case=digest(case_path),task=digest(task) if task.is_file() else None,
              inputs=[(n,h) for _,n,h in sources],pages=args.pages,engine=args.engine,
              backends=dependency_versions(),language=args.language,ocr=args.ocr,
              seconds=args.seconds,task_file=str(task),
              language_data=list(ocr_plan["engines"].get(ocr_plan["preferred"],{}).get("language_data",{}).values()),
              ocr_backend=ocr_plan,poppler_renderer_sha256=renderer_sha)
    run_id=hashlib.sha256(json.dumps(spec,sort_keys=True).encode()).hexdigest()[:20]
    out=args.out
    cache=args.work/run_id
    index_path=out/"evidence/index.json"
    result_path=out/"result.json"
    if (index_path.exists() and read(index_path)["run_id"]!=run_id) or (result_path.exists() and not index_path.exists()):
        raise ValueError("output already belongs to different inputs/options; use a separate output directory")
    index=dict(run_id=run_id,case_id=case_id,configuration=spec,output_contract=case.get("output_contract"),
               task=task.read_text(encoding="utf-8-sig") if task.is_file() else None,
               documents=[],issues=[],phase="extracting")
    if not sources:
        index["issues"].append("no PDF input")
    if not task.is_file():
        index["issues"].append("task.md missing; inspect original case instructions")
    checkpoint=lambda:write(index_path,index)
    had_result=result_path.exists()
    checkpoint()
    if not had_result:
        skeleton=empty_fields(schema_for(case.get("output_contract"))) or {}
        skeleton["case_id"]=case_id
        if "status" in skeleton or not case.get("output_contract"):
            skeleton["status"]="partial"
        if not case.get("output_contract"):
            skeleton["uncertainty"]=["Extraction checkpoint; case answer pending."]
        write(result_path,skeleton)
    deadline=time.monotonic()+args.seconds
    reading_path=out/"document.md"
    reading_path.write_text("# Document reading order\n", encoding="utf-8")
    for path,name,sha in sources:
        did="d"+hashlib.sha256(name.encode()).hexdigest()[:10]
        doc=dict(id=did,path=name,sha256=sha,pages=[],issues=[])
        index["documents"].append(doc)
        try:
            if sha is None:
                raise FileNotFoundError("specified PDF missing")
            if time.monotonic()>=deadline:
                raise TimeoutError("time budget reached before opening source")
            process_document(path,doc,args,out,cache,ocr_plan,deadline,checkpoint)
        except Exception as exc:
            doc["issues"].append(f"{type(exc).__name__}: {exc}")
        view=document_views(doc,out)
        with reading_path.open("a", encoding="utf-8") as combined:
            combined.write(view)
        checkpoint()
    index["reading"]=reading_path.name
    index["phase"]="evidence_ready"
    checkpoint()
    finalized = propose(case,index,out,args.work,automatic=not had_result)
    index["result_status"] = "validated" if finalized or (
        out/"evidence"/f"review-{run_id}.json").exists() else "checkpoint"
    checkpoint()
    print(json.dumps(dict(case_id=case_id,run_id=run_id,pages=sum(len(d["pages"]) for d in index["documents"]),
                          phase=index["phase"],index=str(index_path)),ensure_ascii=True))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("extract")
    p.add_argument("--work",type=Path,default=Path("/app/work"))
    p.add_argument("--pdf",action="append",help="PDF path relative to case.json; repeat for multiple files")
    p.add_argument("--task",type=Path)
    p.add_argument("--pages",help="physical pages, e.g. 1,3-5")
    p.add_argument("--engine",choices=["auto","native","poppler","pypdf"],default="auto")
    p.add_argument("--language",default="eng")
    p.add_argument("--ocr",choices=["auto","off"],default="auto")
    p.add_argument("--ocr-engine",choices=["auto","pymupdf","tesseract"],default="auto")
    p.add_argument("--seconds",type=int,default=650)
    f=sub.add_parser("finish")
    f.add_argument("--review",type=Path,required=True)
    for child in (p,f):
        child.add_argument("--case",type=Path,default=Path("/input/case.json"))
        child.add_argument("--out",type=Path,default=Path("/app/output"))
    r=sub.add_parser("render")
    r.add_argument("--pdf",type=Path,required=True)
    r.add_argument("--page",type=int,required=True)
    r.add_argument("--box",nargs=4,type=float)
    r.add_argument("--png",type=Path,required=True)
    r.add_argument("--evidence",help="use a formula or source anchor as the crop; verifies the source hash")
    r.add_argument("--out",type=Path,default=Path("/app/output"))
    s=sub.add_parser("find",help="search extracted source lines and cross-page candidates")
    s.add_argument("--out",type=Path,default=Path("/app/output"))
    s.add_argument("--phrase",required=True)
    s.add_argument("--pdf",help="exact source path from evidence/index.json")
    s.add_argument("--limit",type=int,default=25)
    c=sub.add_parser("cell",help="look up a complete row label and column heading")
    c.add_argument("--out",type=Path,default=Path("/app/output"))
    c.add_argument("--pdf",required=True)
    c.add_argument("--row",required=True)
    c.add_argument("--column",required=True)
    c.add_argument("--page",type=int)
    c.add_argument("--table",type=int,help="1-based table ordinal on the physical page")
    c.add_argument("--table-number",help="printed table label, e.g. 1 or A.1")
    a=sub.add_parser("atlas",help="render source pages with selectable evidence boxes")
    a.add_argument("--case",type=Path,default=Path("/input/case.json"))
    a.add_argument("--out",type=Path,default=Path("/app/output"))
    a.add_argument("--pdf",required=True,help="exact source path from evidence/index.json")
    a.add_argument("--pages",default="1",help="physical pages, e.g. 1,3-5")
    a.add_argument("--html",type=Path,required=True)
    a.add_argument("--embed",action="store_true",help="embed bounded page images into a standalone HTML")
    args=parser.parse_args()
    if args.action=="extract":
        if args.seconds<1:
            raise ValueError("time budget must be positive")
        if os.environ.get("PDF_EVIDENCE_RUN_CHILD")=="1":
            extract(args)
        else:
            # A native layout/OCR call can block beyond a Python deadline.
            env=dict(os.environ,PDF_EVIDENCE_RUN_CHILD="1",PYTHONDONTWRITEBYTECODE="1")
            try:
                child=subprocess.run([sys.executable,str(Path(__file__).resolve()),*sys.argv[1:]],
                                     timeout=args.seconds+4,env=env)
            except subprocess.TimeoutExpired:
                raise ValueError("time limit: inspect last evidence checkpoint; rerun to resume")
            sys.exit(child.returncode)
    elif args.action=="finish":
        index=read(args.out/"evidence/index.json")
        if digest(args.case)!=index["configuration"]["case"]:
            raise ValueError("case changed since extraction")
        configured_task=Path(index["configuration"]["task_file"])
        if (digest(configured_task) if configured_task.is_file() else None)!=index["configuration"]["task"]:
            raise ValueError("task changed since extraction")
        root=args.case.resolve().parent
        for name,src_hash in index["configuration"]["inputs"]:
            path=(root/name).resolve()
            if not path.is_relative_to(root) or (digest(path) if path.is_file() else None)!=src_hash:
                raise ValueError("PDF changed since extraction: "+name)
        try:
            finalize(read(args.case),index,args.out,read(args.review))
        except Exception as exc:
            write(args.review.parent/"finish-errors.json",{"run_id":index["run_id"],"error":str(exc)})
            raise
        index["result_status"]="validated"
        write(args.out/"evidence/index.json",index)
        print("Validated result.json")
    elif args.action=="find":
        if args.limit < 1:
            parser.error("--limit must be positive")
        index=read(args.out/"evidence/index.json")
        docs=selected_documents(index,args.pdf)
        hits=[]
        for doc in docs:
            pages=[read(args.out/item["file"]) for item in doc["pages"]]
            layout=read(args.out/doc["layout"]) if "layout" in doc else {}
            limit=args.limit-len(hits)
            found=object_lookup(args.phrase,layout,limit)
            if found is None:
                found=passage_matches(pages,layout.get("cross_page_words",[]),args.phrase,limit)
            hits.extend({"file":doc["path"],**hit} for hit in found)
            if len(hits)>=args.limit:
                break
        print(json.dumps(hits,ensure_ascii=True,indent=2))
    elif args.action=="cell":
        if any(value is not None and value<1 for value in (args.page,args.table)):
            parser.error("--page and --table must be positive")
        index=read(args.out/"evidence/index.json")
        doc=selected_documents(index,args.pdf)[0]
        pages=[read(args.out/entry["file"]) for entry in doc["pages"]]
        print(json.dumps(query(pages,args.row,args.column,args.page,args.table,args.table_number),ensure_ascii=True,indent=2))
    elif args.action=="atlas":
        from atlas import build

        index=read(args.out/"evidence/index.json")
        doc=selected_documents(index,args.pdf)[0]
        root=args.case.resolve().parent
        source=(root/doc["path"]).resolve()
        if not source.is_relative_to(root) or not source.is_file() or digest(source)!=doc["sha256"]:
            raise ValueError("original PDF changed since extraction")
        if fitz:
            with fitz.open(source) as pdf:
                pages=list(wanted_pages(args.pages,len(pdf)))
                build(pdf,doc,args.out,pages,args.html,embed=args.embed)
        else:
            pages=list(wanted_pages(args.pages,doc["page_count"]))
            build(None,doc,args.out,pages,args.html,embed=args.embed,pdf_path=source)
    else:
        if not fitz:
            from ocr import poppler_raster,ppm_png
            if args.box or args.evidence:
                raise ValueError("unrotated evidence crops require PyMuPDF; request the full displayed page")
            geometries=poppler_pages(args.pdf,20)
            if not 1<=args.page<=len(geometries):
                raise ValueError("physical page outside the PDF")
            info=geometries[args.page-1]
            ppm,pixels,_,_=poppler_raster(args.pdf,args.page,float(info.get("width")),float(info.get("height")),
                                         time.monotonic()+30)
            args.png.parent.mkdir(parents=True,exist_ok=True)
            args.png.write_bytes(ppm_png(ppm,pixels))
            return
        with fitz.open(args.pdf) as doc:
            if not 1<=args.page<=len(doc):
                raise ValueError("physical page outside the PDF")
            page=doc[args.page-1]
            page.set_rotation(0)
            box=args.box
            if args.evidence:
                if box:
                    raise ValueError("--evidence and --box are mutually exclusive")
                box=evidence_crop(args)
            clip=(fitz.Rect(box) & page.rect) if box else page.rect
            if clip.is_empty or clip.is_infinite:
                raise ValueError("crop box does not intersect the unrotated page")
            args.png.parent.mkdir(parents=True,exist_ok=True)
            page.get_pixmap(matrix=fitz.Matrix(2,2),clip=clip,alpha=False).save(args.png)


def evidence_crop(args):
    index=read(args.out/"evidence/index.json")
    for doc in index["documents"]:
        for entry in doc["pages"]:
            if entry["number"]!=args.page:
                continue
            data=read(args.out/entry["file"])
            record=next((r for r in evidence_records(doc["path"],data) if r["id"]==args.evidence),None)
            if record:
                if digest(args.pdf)!=doc["sha256"]:
                    raise ValueError("render source PDF differs from the extracted document")
                if data["coordinate_system"]!="unrotated crop, top-left, PDF points":
                    raise ValueError("evidence coordinates do not align with the original page renderer")
                box=record.get("crop_box") or record.get("box")
                if not box:
                    raise ValueError("this evidence has no source box")
                return box
    raise ValueError("evidence is absent from the requested physical page")


def selected_documents(index,name):
    docs=[doc for doc in index["documents"] if name is None or doc["path"]==name]
    if name is not None and not docs:
        raise ValueError("PDF name not found in evidence/index.json")
    return docs


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
