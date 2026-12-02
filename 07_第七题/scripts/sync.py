"""Compile an agent-reviewed edit plan against immutable source snapshots. Python 3.9+."""
import argparse
import difflib
import hashlib
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from library import doi, load_library, norm

def read(path):
    return path.read_text(encoding="utf-8-sig")

def save(path, obj):
    data = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    path.write_text(data, encoding="utf-8")

def offsets(text, target):
    if not target:
        return []
    return [m.start() for m in re.finditer(re.escape(target), text)]

def locate(text, target, nth=None):
    hits = offsets(text, target)
    if nth is None and len(hits) == 1:
        return hits[0]
    if isinstance(nth, int) and 1 <= nth <= len(hits):
        return hits[nth - 1]
    raise ValueError("anchor missing or ambiguous: " + str(target)[:80])

def witness(base, data):
    src, quote = read(base / data["file"]), data["quote"]
    pos = locate(src, quote, data.get("occurrence"))
    if not data.get("locator"):
        raise ValueError("source needs page/section/record locator")
    return {**data, "start":pos, "end":pos+len(quote), "line":src.count("\n",0,pos)+1}

def identity(items, origins, plan, base, issues):
    aliases = {k:k for k in items}
    decisions = []
    supplied = {}
    for key, row in items.items():
        supplied[key] = {f:key for f,v in row.items() if v and f != "id"}
    for fix in plan.get("corrections", []):
        key, field = fix["key"], fix["field"]
        if field == "id" or key not in items or items[key].get(field) != fix.get("before"):
            raise ValueError("metadata correction precondition: " + key + "/" + field)
        proof = witness(base, fix["proof"])
        val = fix["after"]
        items[key][field] = doi(val) if field == "DOI" and val else val
        supplied[key][field] = proof
        decisions.append({"action":"correct", **fix, "proof":proof})

    def join(keep, other, reason, proof=None):
        # Keep the chosen edition intact. Cross-version metadata never fills its blanks.
        if reason != "version-selected":
            for f,v in items[other].items():
                if v and not items[keep].get(f):
                    items[keep][f] = v
                    supplied[keep][f] = supplied[other][f]
            names = items[other].get("author", [])
            current = items[keep].get("author", [])
            if names[:len(current)] == current and len(names) > len(current):
                items[keep]["author"] = names
                supplied[keep]["author"] = supplied[other]["author"]
        aliases[other] = keep
        decisions.append({"action":"merge","keep":keep,"other":other,"reason":reason,"proof":proof})

    for merge in plan.get("merges", []):
        keep, other = merge["keep"], merge["other"]
        if keep == other or aliases[keep] != keep or aliases[other] != other:
            raise ValueError("merges must point directly to distinct surviving records")
        reason = merge["reason"]
        if reason not in ("same-work","version-selected"):
            raise ValueError("unsupported merge reason")
        join(keep,other,reason,witness(base,merge["proof"]))

    by_doi, by_title = defaultdict(list), defaultdict(list)
    for key, row in items.items():
        if aliases[key] == key:
            if row.get("DOI"):
                by_doi[row["DOI"]].append(key)
            if row.get("title"):
                by_title[norm(row["title"])].append(key)
    def sig(row):
        names = row.get("author") or [{}]
        first = names[0]
        date = row.get("issued",{}).get("date-parts") or [[]]
        return (norm(row.get("title","")),norm(first.get("family") or first.get("literal","")),
                (date[0] or [None])[0],row.get("type"),norm(row.get("container-title","")),
                norm(row.get("volume","")),norm(row.get("page","")))
    for identifier, group in by_doi.items():
        if not re.fullmatch(r"10\.\d{4,9}/[^\s]+", identifier):
            issues.append({"type":"invalid-doi","keys":group,"value":identifier})
            continue
        if len(group) < 2:
            continue
        columns = list(zip(*(sig(items[k]) for k in group)))
        # A matching first author does not resolve conflicting co-authors.
        author_lists = [[norm(a.get("family") or a.get("literal","")) for a in items[k].get("author",[])] for k in group]
        longest = max(author_lists, key=len)
        author_conflict = any(names != longest[:len(names)] for names in author_lists)
        if author_conflict or any(len(set(filter(None,c)))>1 for c in columns) or not all(sig(items[k])[0] for k in group):
            issues.append({"type":"doi-conflict","keys":group,"doi":identifier})
            continue
        keep = group[0]
        for other in group[1:]:
            join(keep,other,"same DOI and compatible bibliographic fields")
    for key in aliases:
        while aliases[key] != aliases[aliases[key]]:
            aliases[key] = aliases[aliases[key]]
    for group in by_title.values():
        remaining = list(dict.fromkeys(aliases[k] for k in group))
        if len(remaining)>1:
            issues.append({"type":"title-collision","keys":remaining})
    return aliases, decisions, supplied

def markdown(fragment):
    # Retain citation typography. Convert CSL layout wrappers to readable Markdown.
    value = re.sub(r"</?i>", "*", fragment)
    value = re.sub(r"</?b>", "**", value)
    value = re.sub(r"</div>\s*<div[^>]*>", " ", value)
    value = re.sub(r"</?(?:div|span)\b[^>]*>", "", value)
    return html.unescape(value).strip()

def compile_plan(plan, base, dest):
    manuscript = read(base / plan["draft"])
    issues = []
    items, origins = load_library(plan["libraries"],base)
    aliases, decisions, field_sources = identity(items, origins, plan, base, issues)
    patches, audit = [], []
    source_files = {plan["draft"], *(s["file"] for s in plan["libraries"])}
    for decision in decisions:
        if decision.get("proof"):
            source_files.add(decision["proof"]["file"])
    sources = plan.get("sources",{})
    for mark in plan["edits"]:
        old, new = mark["old"], mark["new"]
        start = locate(manuscript,old,mark.get("occurrence"))
        links = []
        if new.count("{{cite}}") != int(bool(mark.get("links"))):
            raise ValueError("expected one citation token per supported cluster: "+old[:80])
        if not mark.get("location") or not mark.get("reason"):
            raise ValueError("edit needs manuscript location and rationale")
        for link in mark.get("links", []):
            key = link["key"]
            canonical = aliases[key]
            if aliases[key] != key and any(d.get("reason") == "version-selected" and d.get("other")==key for d in decisions):
                raise ValueError("cite the selected edition explicitly and recheck its evidence: "+key)
            if link.get("basis") not in ("direct","indirect","identity-only"):
                raise ValueError("classify the evidence for " + key)
            proof = witness(base,link["proof"])
            if proof["file"] not in sources.get(key,[]) + sources.get(canonical,[]):
                raise ValueError("unregistered evidence source for "+key)
            if not link.get("why"):
                raise ValueError("record claim-specific reasoning")
            if link["basis"] != "direct":
                issues.append({"type":link["basis"],"key":key,"location":mark["location"],"why":link["why"]})
            source_files.add(proof["file"])
            links.append({**link,"proof":proof,"canonical":canonical})
        patches.append({"start":start,"end":start+len(old),"before":old,"template":new,"links":links,
                        "location":mark["location"],"reason":mark["reason"]})
    for entry in plan.get("review",[]):
        issues.append({"type":"manual-review",**entry})
    bib = plan.get("bibliography")
    if bib:
        pos = locate(manuscript,bib["old"],bib.get("occurrence"))
        patches.append({"start":pos,"end":pos+len(bib["old"]),"bibliography":True})
    patches.sort(key=lambda r:r["start"])
    for a,b in zip(patches, patches[1:]):
        if a["end"] > b["start"]:
            raise ValueError("overlapping manuscript patches: " + str(b["start"]))
    groups = []
    used = []
    for p in patches:
        if p.get("links"):
            group = []
            for link in p["links"]:
                key = link["canonical"]
                cite = {"id":key, **{k:link[k] for k in ("locator","label","prefix","suffix","suppress-author","author-only") if k in link}}
                if cite not in group:
                    group.append(cite)
                if key not in used:
                    used.append(key)
            p["group"] = len(groups)
            groups.append(group)
    for key in used:
        required = ("title","author","issued")
        for f in required:
            if not items[key].get(f):
                issues.append({"type":"missing-metadata","key":key,"field":f})
    request = {"style":plan.get("style","gb2015"),"items":[items[k] for k in used],"groups":groups}
    if request["style"] not in ("gb2015","gb2015-bilingual","apa") and not plan.get("style_file"):
        raise ValueError("provide the requested CSL style file")
    if plan.get("style_file"):
        request["stylePath"] = str((base / plan["style_file"]).resolve())
        source_files.add(plan["style_file"])
    with tempfile.TemporaryDirectory() as tmp:
        job = Path(tmp) / "request.json"
        save(job,request)
        if groups:
            if not shutil.which("node"):
                raise ValueError("Node unavailable: use the documented CSL fallback")
            run = subprocess.run(["node",str(Path(__file__).with_name("render.js")),str(job)],
                                 capture_output=True,encoding="utf-8",timeout=100)
            if run.returncode:
                raise ValueError("CSL rendering failed: "+run.stderr[-1200:])
            rendered = json.loads(run.stdout)
        else:
            rendered = {"entries":[],"marks":[]}
    entries = rendered["entries"]
    flat_ids = [key for row in entries for key in row["keys"]]
    if sorted(flat_ids) != sorted(used) or len(rendered["marks"])!=len(groups):
        raise ValueError("CSL bibliography/citation identity mismatch")
    references = "\n\n".join(markdown(r["html"]) for r in entries)
    biblio_block = plan.get("heading","## 参考文献") + "\n\n" + references
    chunks, last, written = [], 0, 0
    untouched = []
    def copy_span(left,right):
        nonlocal written
        chunk = manuscript[left:right]
        untouched.append((left,chunk))
        chunks.append(chunk)
        written += len(chunk)
    for patch in patches:
        copy_span(last,patch["start"])
        if patch.get("bibliography"):
            replacement = biblio_block
        else:
            replacement = patch["template"]
            if "group" in patch:
                replacement = replacement.replace("{{cite}}",markdown(rendered["marks"][patch["group"]]))
            audit.append({**patch,"after":replacement,"final_start":written,"final_end":written+len(replacement)})
        chunks.append(replacement)
        written += len(replacement)
        last = patch["end"]
    copy_span(last,len(manuscript))
    if not bib:
        chunks.extend(["\n\n",biblio_block,"\n"])
    revised = "".join(chunks)
    for offset, chunk in untouched:
        for m in re.finditer(r"\[(?:\d+(?:\s*[,，、–—-]\s*\d+)*|@[^\]\n]+)\]|\\cite\w*\{[^}]+\}|<sup>[^<]*\d[^<]*</sup>",chunk):
            pos = offset+m.start()
            if pos not in plan.get("literal_offsets",[]):
                issues.append({"type":"unchecked-marker","value":m[0],"start":pos})
    for a in audit:
        if revised[a["final_start"]:a["final_end"]]!=a["after"]:
            raise ValueError("final text offset mismatch")
    inputs = {f:hashlib.sha256((base/f).read_bytes()).hexdigest() for f in sorted(source_files)}
    return {
        "revised.md":revised,"references.md":references+"\n","library.csl.json":[items[k] for k in flat_ids],
        "changes.diff":"".join(difflib.unified_diff(manuscript.splitlines(keepends=True),revised.splitlines(keepends=True),
                                                      fromfile=plan["draft"],tofile="revised.md")),
        "ledger.json":{"status":"partial" if issues else "ok","inputs_sha256":inputs,"origins":origins,
                       "aliases":aliases,"decisions":decisions,"field_sources":field_sources,"citations":audit,
                       "bibliography":entries,"uncited":[k for k in items if aliases[k] not in used],
                       "issues":issues,"coverage":{"library_records":len(items),"citation_clusters":len(groups),
                                                   "cited_works":len(used),"review_items":len(issues)}}}

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan",type=Path)
    parser.add_argument("out",type=Path,help="new or empty work directory")
    args = parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("use an empty output directory to avoid mixing runs")
    args.out.mkdir(parents=True,exist_ok=True)
    try:
        plan = json.loads(read(args.plan))
        results = compile_plan(plan,args.plan.parent,args.out)
        results["ledger.json"]["plan_sha256"] = hashlib.sha256(args.plan.read_bytes()).hexdigest()
        for name, data in results.items():
            save(args.out/name,data)
        print(json.dumps(results["ledger.json"]["coverage"]))
    except (ValueError, KeyError, OSError, TypeError, AttributeError, IndexError, subprocess.SubprocessError) as exc:
        save(args.out/"failure.json",{"status":"failed","reason":str(exc),"action":"inspect input/plan; repair and rerun in a fresh directory"})
        print(str(exc),file=sys.stderr)
        return 2
    return 0

if __name__ == "__main__":
    sys.exit(main())
