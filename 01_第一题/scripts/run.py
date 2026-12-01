"""CLI for evidence extraction, source rendering and case-specific finalization."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import os
import re
import subprocess
import sys
import time

from contract import empty_fields, finalize, read, schema_for, write
from elements import structure_page
from pages import available_ocr, fallback_page, fitz, native_page, poppler_pages

VERSION="1.0.0"


def digest(path):
    h=hashlib.sha256()
    with path.open("rb") as f:
        for data in iter(lambda:f.read(1024*1024),b""):
            h.update(data)
    return h.hexdigest()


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


def assemble_document(doc,out):
    pages=[read(out/item["file"]) for item in doc["pages"]]
    patterns=defaultdict(set)
    for page in pages:
        for line in page["lines"]:
            if not line.get("box"):
                continue
            y=(line["box"][1]+line["box"][3])/2/page["height"]
            if y<.075 or y>.93:
                txt=re.sub(r"\d+","#",line["text"].strip())
                patterns[(txt,y<.075)].add(page["page"])
    headings=[]
    markdown=[]
    prev=None
    links=[]
    for page in pages:
        markdown.append(f'\n## {doc["path"]} | physical page {page["page"]}\n')
        for ln in page["lines"]:
            b=ln.get("box")
            role=ln["role"]
            if b:
                y=(b[1]+b[3])/2/page["height"]
                key=(re.sub(r"\d+","#",ln["text"].strip()),y<.075)
                if (y<.075 or y>.93) and len(patterns[key])>=2:
                    role="running_header" if y<.075 else "running_footer"
            if role in ("heading","heading_candidate"):
                headings.append({"text":ln["text"],"source":ln["id"],"role":role})
            markdown.append(f'[{ln["id"]} | {role}] {ln.get("display_text",ln["text"])}')
        for t in page["tables"]:
            if prev and page["page"]==prev["page"]+1 and t.get("number") and t.get("number")==prev.get("number"):
                c=t.get("caption","")
                headers={cell["col"]:cell["text"] for cell in t["cells"] if cell["row"]==1}
                geometry=[round((cell["box"][0]-t["box"][0])/max(1,t["box"][2]-t["box"][0]),2)
                          for cell in t["cells"] if cell["row"]==1]
                aligned=len(geometry)==len(prev["geometry"]) and all(abs(x-y)<0.04 for x,y in zip(geometry,prev["geometry"]))
                if re.search(r"continu|续",c,re.I) and headers==prev["headers"] and headers and aligned:
                    links.append({"previous":prev["id"],"continued_by":t["id"],"headers":headers})
            prev=dict(id=t["id"],page=page["page"],number=t.get("number"),
                      geometry=[round((c["box"][0]-t["box"][0])/max(1,t["box"][2]-t["box"][0]),2)
                                for c in t["cells"] if c["row"]==1],
                      headers={c["col"]:c["text"] for c in t["cells"] if c["row"]==1})
    doc["headings"]=headings
    doc["table_continuations"]=links
    file=out/"evidence"/doc["id"]/"reading.md"
    file.parent.mkdir(parents=True,exist_ok=True)
    file.write_text("\n".join(markdown)+"\n",encoding="utf-8")
    doc["reading"]=file.relative_to(out).as_posix()


def process_document(path,doc,args,out,cache,ocr_data,deadline,checkpoint):
    engine=args.engine
    resource=None
    errors=[]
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
    if resource is None:
        raise RuntimeError("requested engine unavailable")
    doc.update(engine=engine,engine_notes=errors,page_count=len(resource))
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
                if cached.exists():
                    current=read(cached)
                else:
                    if engine=="native":
                        current=native_page(resource[number-1],pid,args.language,ocr_data,deadline)
                    else:
                        current=fallback_page(resource[number-1],number,pid,engine)
                    structure_page(current)
                    # Do not cache a page with a transient OCR failure/time limit.
                    if not any(i.get("ocr") in ("failed","unavailable_or_time_budget") for i in current["images"]):
                        write(cached,current)
                write(out/target,current)
                doc["pages"].append(dict(number=number,file=target,line_count=len(current["lines"]),
                                         table_count=len(current["tables"]),issues=current["issues"]))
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
    task=args.task or root/"task.md"
    paths=sorted(p for p in root.rglob("*") if p.is_file() and p.suffix.lower()==".pdf") if not args.pdf else [root/p for p in args.pdf]
    sources=[]
    for p in dict.fromkeys(paths):
        rp=p.resolve()
        if not rp.is_relative_to(root):
            raise ValueError("selected PDF must be inside case input directory")
        sources.append((rp,rp.relative_to(root).as_posix(),digest(rp) if rp.is_file() else None))
    ocr_data=available_ocr(args.language) if args.ocr=="auto" else None
    scripts=sorted(Path(__file__).parent.glob("*.py"))
    spec=dict(version=VERSION,code=hashlib.sha256("".join(digest(p) for p in scripts).encode()).hexdigest(),
              case=digest(case_path),task=digest(task) if task.is_file() else None,
              inputs=[(n,h) for _,n,h in sources],pages=args.pages,engine=args.engine,
              pymupdf=getattr(fitz,"VersionBind",None),language=args.language,ocr=args.ocr,
              language_data=[digest(Path(ocr_data)/(lang+".traineddata")) for lang in args.language.split("+")] if ocr_data else [])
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
    checkpoint()
    if not result_path.exists():
        skeleton=empty_fields(schema_for(case.get("output_contract"))) or {}
        skeleton["case_id"]=case_id
        if "status" in skeleton or not case.get("output_contract"):
            skeleton["status"]="partial"
        if not case.get("output_contract"):
            skeleton["uncertainty"]=["Extraction checkpoint; case answer pending."]
        write(result_path,skeleton)
    deadline=time.monotonic()+args.seconds
    for path,name,sha in sources:
        did="d"+hashlib.sha256(name.encode()).hexdigest()[:10]
        doc=dict(id=did,path=name,sha256=sha,pages=[],issues=[])
        index["documents"].append(doc)
        try:
            if sha is None:
                raise FileNotFoundError("specified PDF missing")
            process_document(path,doc,args,out,cache,ocr_data,deadline,checkpoint)
        except Exception as exc:
            doc["issues"].append(f"{type(exc).__name__}: {exc}")
        assemble_document(doc,out)
        checkpoint()
    index["phase"]="evidence_ready"
    checkpoint()
    print(json.dumps(dict(case_id=case_id,run_id=run_id,pages=sum(len(d["pages"]) for d in index["documents"]),
                          phase=index["phase"],index=str(index_path)),ensure_ascii=True))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="action",required=True)
    p=sub.add_parser("extract")
    p.add_argument("--work",type=Path,default=Path("/app/work/pdf-reader"))
    p.add_argument("--pdf",action="append",help="PDF path relative to case.json; repeat for multiple files")
    p.add_argument("--task",type=Path)
    p.add_argument("--pages",help="physical pages, e.g. 1,3-5")
    p.add_argument("--engine",choices=["auto","native","poppler","pypdf"],default="auto")
    p.add_argument("--language",default="eng")
    p.add_argument("--ocr",choices=["auto","off"],default="auto")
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
        for name,src_hash in index["configuration"]["inputs"]:
            path=args.case.resolve().parent/name
            if (digest(path) if path.is_file() else None)!=src_hash:
                raise ValueError("PDF changed since extraction: "+name)
        finalize(read(args.case),index,args.out,read(args.review))
        print("Validated result.json")
    else:
        if not fitz:
            raise ValueError("render requires PyMuPDF; use the available runtime renderer")
        with fitz.open(args.pdf) as doc:
            if not 1<=args.page<=len(doc):
                raise ValueError("physical page outside the PDF")
            page=doc[args.page-1]
            page.set_rotation(0)
            clip=fitz.Rect(args.box) if args.box else page.rect
            args.png.parent.mkdir(parents=True,exist_ok=True)
            page.get_pixmap(matrix=fitz.Matrix(2,2),clip=clip,alpha=False).save(args.png)


if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        sys.exit(f"{type(exc).__name__}: {exc}")
