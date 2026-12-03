"""Find candidate passages, then re-open exact evidence and manuscript anchors offline."""
import argparse
from collections import Counter
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unicodedata

TEXT = {".md", ".txt", ".tex", ".ltx", ".csv", ".tsv", ".json", ".bib", ".rst", ".yaml", ".yml"}
HIGH = re.compile(r"\d|\\cite|significan|caus|improv|increase|decrease|compar|only|prov[ei]|higher|lower|导致|证明|显著|升高|降低|优于|相比", re.I)
STOP = set("with that from this were which have their than they there table section begin end label cite input document and the for are was".split())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inside(base, rel):
    name = Path(rel)
    path = (base / name).resolve()
    if name.is_absolute() or base not in path.parents:
        raise ValueError("outside input directory: " + str(rel))
    return path


def words(text):
    text = unicodedata.normalize("NFKC", text).lower()
    answer = [s for s in re.findall(r"[a-z0-9]+(?:[.][0-9]+)?", text) if s not in STOP]
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        answer.extend(run[i:i+2] for i in range(max(1, len(run)-1)))
    return answer


def pages(path):
    if path.suffix.lower() != ".pdf":
        if path.suffix.lower() not in TEXT:
            raise ValueError("unsupported format; inspect the original")
        return [path.read_text(encoding="utf-8-sig").splitlines()]
    try:
        import fitz
    except ImportError:
        tool = shutil.which("pdftotext")
        if not tool:
            raise ValueError("PDF reader unavailable; open pages or use OCR")
        proc = subprocess.run([tool, "-layout", "-enc", "UTF-8", str(path), "-"], capture_output=True, timeout=45)
        if proc.returncode:
            raise ValueError("pdftotext failed")
        parts = proc.stdout.decode("utf-8").split("\f")
        if parts and not parts[-1].strip():
            parts.pop()
        return [s.splitlines() for s in parts]
    with fitz.open(str(path)) as pdf:
        return [page.get_text("text", sort=True).splitlines() for page in pdf]


def textline(line, tex):
    return re.split(r"(?<!\\)%", line)[0] if tex else line


def candidates(base, exclude):
    rows, notes = [], []
    for path in sorted(base.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(base).as_posix()
        try:
            src = inside(base, rel)
            if src in exclude:
                continue
            doc = pages(src)
            for num, lines in enumerate(doc, 1):
                if not any(s.strip() for s in lines):
                    notes.append([rel, num, "no readable text; inspect original page"])
                for start in range(0, len(lines), 5):
                    selection = lines[start:start+7]
                    excerpt = "\n".join(selection).strip()
                    if not excerpt:
                        continue
                    header = " ".join(lines[:2]) if path.suffix.lower() in {".csv", ".tsv"} else ""
                    rows.append(dict(file=rel, page=num, lines=[start+1, start+len(selection)],
                                     excerpt=excerpt[:1700], tokens=Counter(words(rel+" "+header+" "+excerpt[:5000]))))
        except Exception as exc:
            notes.append([rel, None, str(exc)])
    return rows, notes


def discover(args):
    root = args.sources.resolve()
    briefs = {root/"task.md", root/"case.json"}
    if args.task:
        briefs.add(args.task.resolve())
    excluded = set() if args.include_brief else {p for p in briefs if p.is_file() and root in p.parents}
    rows, notes = candidates(root, excluded)
    queries = [("request", q) for q in args.query]
    if args.task:
        queries.extend(("task", c.strip()) for c in re.split(r"[\n。！？]|(?<=[.!?])\s+", args.task.read_text(encoding="utf-8-sig")) if c.strip())
    draft = []
    if args.draft:
        for p in sorted(args.draft.rglob("*.tex")):
            for n, line in enumerate(p.read_text(encoding="utf-8-sig").splitlines(), 1):
                line = textline(line, True).strip()
                if HIGH.search(line):
                    draft.append(("%s:%d" % (p.relative_to(args.draft).as_posix(), n), line))
    # Interleave task and old-manuscript queries so a verbose brief cannot suppress the draft.
    mixed = []
    for i in range(max(len(queries), len(draft))):
        if i < len(queries):
            mixed.append(queries[i])
        if i < len(draft):
            mixed.append(draft[i])
    df = Counter(term for row in rows for term in row["tokens"].keys())
    lengths = [sum(r["tokens"].values()) for r in rows]
    mean = sum(lengths) / max(1, len(rows)) or 1
    results = []
    for origin, q in mixed[:args.budget]:
        scores = []
        terms = sorted(set(words(q)))
        for i, row in enumerate(rows):
            score = 0
            for token in terms:
                tf = row["tokens"][token]
                if tf:
                    idf = math.log(1 + (len(rows)-df[token]+0.5)/(df[token]+0.5))
                    score += idf * tf * 2.2 / (tf+1.2*(0.25+0.75*lengths[i]/mean))
            if score:
                scores.append((-score, i))
        seen_files, seen_pages = set(), set()
        first, other_pages, same_page = [], [], []
        for _, i in sorted(scores):
            row = rows[i]
            key = (row["file"], row["page"])
            if row["file"] not in seen_files:
                first.append(i)
            elif key not in seen_pages:
                other_pages.append(i)
            else:
                same_page.append(i)
            seen_files.add(row["file"])
            seen_pages.add(key)
        hits = [{k:v for k,v in rows[i].items() if k != "tokens"} for i in (first+other_pages+same_page)[:args.limit]]
        results.append(dict(origin=origin, query=q[:800], hits=hits))
    return dict(queries=results, omitted_queries=max(0,len(mixed)-args.budget),
                unreadable=notes, excluded_briefs=sorted(p.relative_to(root).as_posix() for p in excluded),
                indexed_passages=len(rows), status="candidates_only")


def norm(s):
    return " ".join(unicodedata.normalize("NFKC", s).split())


def locate(doc, quote, page=None, tex=False):
    # Map a normalized, multiline match back to the actual source line where it begins.
    needle = norm(quote)
    if not needle:
        raise ValueError("empty quote")
    pattern = re.escape(needle)
    if needle[0].isdigit():
        pattern = r"(?<![\d+\-−])(?<!\d[.,])" + pattern
    if needle[-1].isdigit():
        pattern += r"(?!\d|[.,]\d|[eE][+\-]?\d)"
    found = []
    for n, lines in enumerate(doc, 1):
        if page is not None and page != n:
            continue
        parts = [norm(textline(s, tex)) for s in lines]
        positions, merged = [], []
        offset = 0
        for i, part in enumerate(parts, 1):
            if part:
                positions.append((offset, i))
                merged.append(part)
                offset += len(part)+1
        joined = " ".join(merged)
        for m in re.finditer(pattern, joined):
            line = next(i for pos, i in reversed(positions) if pos <= m.start())
            found.append({"page":n, "line":line})
    return found


def verify(args):
    src, target = args.sources.resolve(), args.draft.resolve()
    specs = json.loads(args.decisions.read_text(encoding="utf-8-sig"))
    if not isinstance(specs, list) or not specs:
        raise ValueError("provide a non-empty decisions array")
    cache, targets, evidence_hashes, rows, used = {}, {}, {}, [], set()
    inventory = None
    def scan(base, rel, quote, page=None):
        path = inside(base, rel)
        if path not in cache:
            cache[path] = (pages(path), digest(path))
        doc, sha = cache[path]
        (targets if base == target else evidence_hashes)[rel] = sha
        return locate(doc, quote, page, path.suffix.lower() in {".tex",".ltx"})
    if src == target:
        raise ValueError("use separate original material and manuscript roots")
    for spec in specs:
        errors, checked = [], []
        uid = spec.get("id")
        state = spec.get("state")
        if not uid or uid in used or not spec.get("issue") or not spec.get("decision"):
            errors.append("require distinct id, issue and editorial decision")
        used.add(uid)
        if state not in ("resolved", "bounded", "open") or state == "bounded" and not spec.get("limit"):
            errors.append("invalid state or missing stated limit")
        for kind, base in (("evidence",src), ("targets",target)):
            anchors = spec.get(kind, [])
            if not anchors and state != "open":
                errors.append("missing "+kind)
            for a in anchors:
                try:
                    role = a.get("role")
                    if kind == "evidence" and role not in ("supports","qualifies","contradicts"):
                        raise ValueError("missing evidence role")
                    hits = scan(base, a["file"], a["quote"], a.get("page"))
                    checked.append(dict(kind=kind, file=a["file"], role=role, locations=hits))
                    if len(hits) != 1:
                        errors.append("{} {}: {} matching anchors".format(kind,a["file"],len(hits)))
                except (OSError, KeyError, ValueError, RuntimeError) as exc:
                    errors.append("{}: {}".format(kind,exc))
        if state != "open" and not any(a.get("role") in ("supports","qualifies") for a in spec.get("evidence", [])):
            errors.append("no supporting or qualifying evidence")
        for stale in spec.get("stale", []):
            if stale.get("file"):
                files = [stale["file"]]
            else:
                inventory = sorted(p.relative_to(target).as_posix() for p in target.rglob("*")
                                   if p.is_file() and p.suffix.lower() in (".tex",".ltx"))
                files = inventory
            for rel in files:
                try:
                    hits = scan(target,rel,stale["quote"])
                    if hits:
                        errors.append("superseded wording present: "+rel+" "+str(hits))
                except (OSError, KeyError, ValueError, RuntimeError) as exc:
                    errors.append(str(exc))
        rows.append(dict(id=uid,state=state,anchors=checked,errors=errors))
    return dict(format="manuscript-decisions-1", complete_allowed=all(
        r["state"]!="open" and not r["errors"] for r in rows), items=rows,
        target_hashes=targets, source_hashes=evidence_hashes, tex_inventory=inventory)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmds = cli.add_subparsers(dest="command", required=True)
    find = cmds.add_parser("discover")
    find.add_argument("sources",type=Path)
    find.add_argument("--draft",type=Path)
    find.add_argument("--task",type=Path)
    find.add_argument("--query", action="append",default=[])
    find.add_argument("--include-brief", action="store_true",
                      help="also search the case or task itself when it contains primary facts")
    find.add_argument("--limit",type=int,default=3)
    find.add_argument("--budget",type=int,default=12)
    check = cmds.add_parser("verify")
    check.add_argument("decisions",type=Path)
    check.add_argument("sources",type=Path)
    check.add_argument("draft",type=Path)
    for cmd in (find,check):
        cmd.add_argument("--report",type=Path,required=True)
    args = cli.parse_args()
    try:
        if not args.sources.is_dir() or (args.draft and not args.draft.is_dir()):
            raise ValueError("missing input directory")
        if args.command=="discover" and (args.limit<1 or args.budget<1):
            raise ValueError("limits must be positive")
        report = discover(args) if args.command=="discover" else verify(args)
        code = 0 if report.get("complete_allowed",True) else 2
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
        report, code = {"error":str(exc),"complete_allowed":False}, 1
    args.report.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=str(args.report.parent), delete=False) as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
        tmp = f.name
    os.replace(tmp,args.report)
    print(args.report)
    return code

if __name__ == "__main__":
    raise SystemExit(main())
