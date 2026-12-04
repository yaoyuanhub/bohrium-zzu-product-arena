"""Case entry point: inspect, run and verify a citation-management task."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path
from zipfile import ZipFile, BadZipFile
from check_case import inspect as check_contract
from evidence import digest, read, save
from engine import make, audit, project, LOAD_ERRORS
from native import projection
import catalog
import author_review
import field_evidence


def load(path):
    return json.loads(read(path))


@contextmanager
def output_lock(out):
    path=out.parent/("."+out.name+".citation-sync.lock")
    with path.open("a+b") as stream:
        if not path.stat().st_size:
            stream.write(b"0")
            stream.flush()
        stream.seek(0)
        try:
            if os.name=="nt":
                import msvcrt
                msvcrt.locking(stream.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(stream,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("output is already being written; retry with the same inputs") from exc
        yield

def inspect_case(casefile,work):
    base=casefile.parent
    case=load(casefile)
    task=base/"task.md"
    inventory=[]
    for path in sorted(base.rglob("*")):
        if not path.is_file() or path.is_symlink():
            continue
        name=path.relative_to(base).as_posix()
        rec=dict(file=name,bytes=path.stat().st_size,sha256=digest(path))
        try:
            ext=path.suffix.lower()
            if ext==".pdf":
                out=work/("pdf-"+rec["sha256"][:16]+".txt")
                try:
                    subprocess.run(["pdftotext","-layout","-enc","UTF-8",str(path),str(out)],check=True,capture_output=True,timeout=50)
                    txt=read(out)
                    rec["extractor"]="pdftotext-layout"
                except (OSError,subprocess.SubprocessError):
                    import fitz
                    with fitz.open(path) as doc:
                        txt="\f".join(page.get_text(sort=True) for page in doc)
                    save(out,txt)
                    rec["extractor"]="PyMuPDF"
                rec.update(transcript=str(out.resolve()),characters=len(txt.strip()),pages=len(txt.rstrip("\f").split("\f")))
                if not txt.strip():
                    rec["review"]="image-only PDF; use OCR and visually verify relevant pages"
            elif ext==".docx":
                txt,blocks=projection(path)
                save(work/("blocks-"+rec["sha256"][:16]+".json"),[dict(part=p,paragraph=i+1,text=t) for p,i,t in blocks])
                with ZipFile(path) as z:
                    fields=sum(len(re.findall(rb"<w:(?:fldSimple|instrText)\b",z.read(n))) for n in z.namelist() if n.startswith("word/") and n.endswith(".xml"))
                rec.update(paragraphs=len(blocks),field_instructions=fields)
            elif ext in (".md",".tex",".xml",".nxml",".txt"):
                txt=read(path)
                rec["candidate_lines"]=[i for i,line in enumerate(txt.splitlines(),1) if re.search(
                    r"^#|\\(?:[A-Za-z]*cite|begin\{refsection|begin\{refsegment|caption|footnote)|ref-type=.bibr|<ref-list|\[\d+|\[\^",line)][:1000]
        except LOAD_ERRORS+(BadZipFile,) as exc:
            rec["review"]=str(exc)
        inventory.append(rec)
    result=dict(case_id=case.get("case_id"),task=read(task) if task.exists() else None,
                output_contract=case.get("output_contract"),files=inventory)
    save(work/"inventory.json",result)
    return dict(case_id=result["case_id"],files=len(inventory),inventory=str(work/"inventory.json"))


def verify(casefile,root):
    ledger=load(root/"ledger.json")
    result=load(root/"result.json")
    errors,notes=check_contract(load(casefile),result,root)
    if ledger.get("case_id")!=result.get("case_id"):
        errors.append("case ID differs between ledger and result")
    if ledger.get("result_sha256") and digest(root/"result.json")!=ledger["result_sha256"]:
        errors.append("structured result differs from verified output")
    for field in ("changes","citation_map","manuscript"):
        if field in result and result[field]!=ledger.get(field):
            errors.append("result/ledger mismatch: "+field)
    if ("uncertainty" in result and result["uncertainty"]!=ledger["issues"]) or (ledger.get("run_status")=="complete" and ledger["issues"]):
        errors.append("status or uncertainty does not match ledger")
    for name,expected in ledger["artifact_hashes"].items():
        p=root/name
        if not p.is_file() or digest(p)!=expected:
            errors.append("changed or missing output: "+name)
    for name,expected in ledger["sources"].items():
        p=casefile.parent/name
        if not p.exists() and name in ledger.get("source_snapshots",{}):
            p=root/ledger["source_snapshots"][name]
        if not p.is_file() or digest(p)!=expected:
            errors.append("changed or missing source: "+name)
    if not errors:
        errors.extend(field_evidence.verify_fields(root,casefile.parent,ledger))
        diagnostics=[] if ledger["kind"]=="catalog" else audit(root,ledger)
        if ledger["kind"]=="catalog":
            errors.extend(catalog.verify_catalog(root,ledger))
        errors.extend(str(d) for d in diagnostics if d not in ledger["issues"])
        for citation in ledger["citation_map"]:
            for link in citation["links"]:
                row=ledger["records"].get(link["canonical"])
                if not row or row["canonical"]!=link["canonical"]:
                    errors.append("citation to unknown or noncanonical record")
                for proof in link["proofs"]:
                    path=casefile.parent/proof["file"]
                    if not path.exists() and proof["file"] in ledger.get("source_snapshots",{}):
                        path=root/ledger["source_snapshots"][proof["file"]]
                    s=read(path)
                    if s[proof["start"]:proof["end"]]!=proof["quote"] or proof["sha256"]!=ledger["sources"].get(proof["file"]):
                        errors.append("source does not contain recorded evidence: "+proof["file"])
    status=ledger.get("run_status",result.get("status"))
    return dict(status=status,verified=not errors,ready_for_delivery=not errors and status=="complete",
                open_issues=len(ledger["issues"]),issue_types=sorted({x["type"] for x in ledger["issues"]}),
                unresolved_references=ledger.get("unresolved_references"),errors=errors,manual=notes)


def run(casefile,planfile,out):
    base=casefile.parent
    case=load(casefile)
    tag=".citation-sync-owned.json"
    owned=set()
    if (out/tag).exists():
        manifest=load(out/tag)
        if manifest.get("case_id")!=case["case_id"]:
            raise ValueError("use a separate output directory for each case")
        owned=set(manifest["files"])
        if any(Path(n).name!=n or n in (".","..",tag) for n in owned):
            raise ValueError("invalid existing ownership manifest")
    with tempfile.TemporaryDirectory(dir=out.parent) as scratch:
        dest=Path(scratch)
        plan=None
        try:
            plan=load(planfile)
            if plan.get("mode")=="catalog":
                r=catalog.deliver(case,base,plan,dest)
            else:
                r=make(case,base,plan,dest)
            ledger=load(dest/"ledger.json")
            ledger["field_decisions"]=field_evidence.decision_rows(ledger,load(dest/"library.json"))
            save(dest/"field-evidence.json",dict(fields=ledger["field_decisions"],conflicts=[i for i in ledger["issues"]
                 if i.get("type") in ("metadata-error","doi-conflict","title-collision","merge-review")]))
            ledger["artifact_hashes"]["field-evidence.json"]=digest(dest/"field-evidence.json")
            r["field_evidence"]="field-evidence.json"
            if "identity_checks" in plan:
                save(dest/"identity-checks.json",plan["identity_checks"])
                ledger["artifact_hashes"]["identity-checks.json"]=digest(dest/"identity-checks.json")
                for source,sha in plan["registry_receipts"].items():
                    if digest(base/source)!=sha:
                        raise ValueError("changed metadata receipt")
                    ledger["sources"][source]=sha
                r["identity_checks"]="identity-checks.json"
            for path in (casefile,base/"task.md",planfile):
                if path.exists():
                    ledger["sources"][os.path.relpath(path,base)]=digest(path)
            # An evaluator may retain outputs without the temporary work directory.
            ledger["source_snapshots"]={}
            for name,sha in ledger["sources"].items():
                source=(base/name).resolve()
                if source.is_relative_to(base.resolve()):
                    continue
                filename="snapshot-"+sha+source.suffix.lower()
                if not (dest/filename).exists():
                    shutil.copyfile(source,dest/filename)
                ledger["source_snapshots"][name]=filename
                ledger["artifact_hashes"][filename]=sha
            r["sources"]=dict(ledger["sources"])
            ledger["run_status"]=r["status"]
            r["author_review"]="author-review.md"
            save(dest/r["author_review"],author_review.render(ledger,r,plan))
            ledger["artifact_hashes"][r["author_review"]]=digest(dest/r["author_review"])
            save(dest/"result.json",project(case,plan,r))
            ledger["result_sha256"]=digest(dest/"result.json")
            save(dest/"ledger.json",ledger)
            validation=verify(casefile,dest)
            if validation["errors"]:
                r["status"]="partial"
                r["uncertainty"].append(dict(type="final-verification",errors=validation["errors"]))
                ledger["issues"]=r["uncertainty"]
                ledger["run_status"]=r["status"]
                save(dest/r["author_review"],author_review.render(ledger,r,plan))
                ledger["artifact_hashes"][r["author_review"]]=digest(dest/r["author_review"])
                save(dest/"result.json",project(case,plan,r))
                ledger["result_sha256"]=digest(dest/"result.json")
                save(dest/"ledger.json",ledger)
            code=0 if validation["verified"] else 2
        except LOAD_ERRORS+(BadZipFile,) as exc:
            # A failed retry must not expose stale complete artifacts.
            for artifact in dest.iterdir():
                if artifact.is_file():
                    artifact.unlink()
            r=dict(case_id=case["case_id"],status="failed",sources=[casefile.name],
                   uncertainty=[dict(type="compile-failure",reason=str(exc))],changes=[])
            if isinstance(plan,dict) and isinstance(plan.get("draft"),str):
                draft=base/plan["draft"]
                if draft.is_file():
                    name="input-draft"+draft.suffix
                    shutil.copyfile(draft,dest/name)
                    r.update(manuscript=name,sources={plan["draft"]:digest(draft)})
            save(dest/"result.json",r)
            code=2
        names={p.name for p in dest.iterdir() if p.is_file()}
        if any((out/n).exists() and n not in owned for n in names):
            raise ValueError("refusing to overwrite unrelated artifacts; choose a separate output directory")
        out.mkdir(parents=True,exist_ok=True)
        # Publish the new manifest and result only after its artifacts are in place.
        for n in sorted(names-{"result.json"}):
            os.replace(dest/n,out/n)
        os.replace(dest/"result.json",out/"result.json")
        for n in owned-names:
            if (out/n).is_file():
                (out/n).unlink()
        save(out/tag,dict(case_id=case["case_id"],files=sorted(names)))
        return dict(case_id=case["case_id"],status=r["status"],issues=len(r["uncertainty"]),output=str(out),
                    first_issue=r["uncertainty"][:1]),code


def checkpoint(casefile,draft,out):
    case=load(casefile)
    if not draft.is_file() or casefile.parent not in draft.parents:
        raise ValueError("checkpoint requires an actual draft in the case directory")
    if out.exists() and any(out.iterdir()):
        raise ValueError("checkpoint may only initialize an empty output directory")
    out.mkdir(parents=True,exist_ok=True)
    name="input-draft"+draft.suffix
    shutil.copyfile(draft,out/name)
    result=dict(case_id=case["case_id"],status="partial",manuscript=name,sources={str(draft.relative_to(casefile.parent)):digest(draft)},
                changes=[],citation_map=[],uncertainty=[dict(type="in-progress",reason="original draft saved; evidence review and bibliography synchronization pending")])
    save(out/"result.json",result)
    save(out/".citation-sync-owned.json",dict(case_id=case["case_id"],files=[name,"result.json"]))
    return dict(case_id=case["case_id"],status="partial",manuscript=name)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    for cmd in ("inspect","checkpoint","run","verify"):
        p=sub.add_parser(cmd)
        p.add_argument("--case",type=Path,default=Path("/input/case.json"))
        if cmd=="inspect":
            p.add_argument("--work",type=Path,default=Path("/app/work"))
        else:
            p.add_argument("--out",type=Path,default=Path("/app/output"))
        if cmd=="run":
            p.add_argument("--plan",type=Path,required=True)
        if cmd=="checkpoint":
            p.add_argument("--draft",type=Path,required=True)
    args=parser.parse_args()
    case=args.case.resolve()
    target=(args.work if args.command=="inspect" else args.out).resolve()
    if args.command!="verify" and (case.parent==target or case.parent in target.parents or target in case.parents):
        parser.error("work/output and input must be separate directories")
    code=0
    try:
        if args.command=="inspect":
            target.mkdir(parents=True,exist_ok=True)
            result=inspect_case(case,target)
        elif args.command=="run":
            target.parent.mkdir(parents=True,exist_ok=True)
            with output_lock(target):
                result,code=run(case,args.plan.resolve(),target)
        elif args.command=="checkpoint":
            target.parent.mkdir(parents=True,exist_ok=True)
            with output_lock(target):
                result=checkpoint(case,(case.parent/args.draft).resolve(),target)
        else:
            result=verify(case,target)
            code=0 if result["verified"] else 2
    except LOAD_ERRORS+(BadZipFile,) as exc:
        result,code=dict(status="failed",error=str(exc)),2
    print(json.dumps(result,ensure_ascii=False,indent=2))
    return code

if __name__=="__main__":
    raise SystemExit(main())

