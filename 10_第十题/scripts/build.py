"""Build a disposable copy of an editable LaTeX project. Python 3.8+."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

from citations import check as check_citation
from handoff import aux_files, compare, expectations, interface
from tex_source import candidates, visible

ENGINES = ("pdflatex", "xelatex", "lualatex")
AUX = (".aux", ".toc", ".lof", ".lot", ".out", ".bcf", ".run.xml", ".nav", ".snm")
TRANSIENT = (".aux", ".toc", ".lof", ".lot", ".bcf", ".run.xml", ".blg", ".fls",
             ".fdb_latexmk", ".synctex.gz", ".nav", ".snm")
MARKERS = [
    ("permission", r"permission denied|access (?:is )?denied|read.only file system|拒绝访问|权限不足|I can't write on file"),
    ("backend-runtime", r"Can't call method .+ on an undefined value|segmentation fault"),
    ("package-options", r"Option clash for package"),
    ("missing-input", r"(?:File .+ not found|I can't find file|couldn't open (?:database|style) file)"),
    ("font", r"(?:fontspec error|font .+ (?:cannot be found|not loadable)|missing character:)"),
    ("macro", r"Undefined control sequence"),
    ("alignment", r"(?:Extra alignment tab|Misplaced alignment tab|Misplaced \\noalign)"),
    ("math-or-group", r"(?:Missing \$ inserted|Missing [}{] inserted|ended by \\end|Runaway argument)"),
    ("duplicate", r"(?:multiply.defined|destination with the same identifier|duplicate ignored)"),
    ("unresolved", r"(?:Citation|Reference) .+ undefined|undefined (?:references|citations)|I didn't find a database entry|not find a database entry"),
    ("rerun", r"Rerun to get|Label\(s\) may have changed|Please \(re\)run (?:Biber|LaTeX)|Please rerun LaTeX|rerunfilecheck Warning: File .+ has changed"),
    ("layout", r"Overfull \\[hv]box"),
    ("backend-warning", r"^(?:WARN\s+-|Warning--)"),
    ("index-entry", r"!! Input index error|[1-9]\d* rejected"),
    ("missing-product", r"(?:^No file |File .+ not found.*)(?:.+\.(?:bbl|gls|acr|ind|nls|glstex))\b"),
    ("error", r"^!|^.+?:\d+:\s|(?:LaTeX|Package .+) Error:|Emergency stop|Fatal error|^ERROR\s+-"),
]


def dump(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def read(path):
    return path.read_bytes().decode("utf-8", errors="replace")


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 18), b""):
            h.update(chunk)
    return h.hexdigest()


def under(path, root):
    return path == root or root in path.parents


def incoming_engine(root, main):
    raw = read(root / main)
    hint = re.search(r"(?im)^\s*%\s*!TeX\s+program\s*=\s*([\w-]+)", raw)
    if hint:
        if hint.group(1).lower() not in ENGINES:
            raise ValueError("Use template's native toolchain: " + hint.group(1))
        return hint.group(1).lower()
    active = visible(raw)
    if re.search(r"\\(?:usepackage|RequirePackage).*?\{[^}]*\b(?:fontspec|xeCJK|unicode-math)\b", active):
        return "xelatex"
    return "pdflatex"


def diagnostics(raw):
    found = []
    seen = set()
    lines = raw.splitlines()
    for i, line in enumerate(lines, 1):
        if re.search(r"\bInfo:", line):
            continue
        for kind, pattern in MARKERS:
            if re.search(pattern, line, re.I):
                clean = line.strip()
                if (kind, clean) not in seen:
                    seen.add((kind, clean))
                    item = {"kind": kind, "log_line": i, "message": clean[:700]}
                    location = re.match(r"^(.+\.(?:tex|ltx|cls|sty|def|bib)):(\d+):", clean, re.I)
                    if location:
                        item.update(file=location.group(1), line=int(location.group(2)))
                    if kind in {"macro", "alignment", "math-or-group", "missing-input", "error"}:
                        item["context"] = "\n".join(lines[i:i + 4])[:600]
                    found.append(item)
                break
    return found


def state(folder, stem):
    # Include nested chapter aux files and job navigation files; exclude log/PDF clocks.
    files = set(folder.rglob("*.aux"))
    files.update(folder / (stem + ext) for ext in AUX)
    return {f.relative_to(folder).as_posix(): digest(f) for f in sorted(files) if f.is_file()}


def cause(issues, project, main, loaded):
    relevant = [d for d in issues if d["kind"] in {
        "permission", "backend-runtime", "missing-input", "font", "package-options",
        "macro", "alignment", "math-or-group", "error"}]
    if not relevant:
        return None
    lead = next((d for d in relevant if d["kind"] != "error"), relevant[0])
    if lead["kind"] == "missing-input" and "file" not in lead:
        miss = re.search(r"(?:File\s+[\x27\x22\x60]([^\x27\x22\x60]+)[\x27\x22\x60]\s+not found|"
                         r"(?:database|style) file\s+([^\s]+))", lead["message"], re.I)
        if miss:
            name = (miss[1] or miss[2]).strip()
            uses = re.compile(r"\\(?:usepackage|RequirePackage|documentclass|LoadClass|input|include|"
                              r"includegraphics|bibliography|addbibresource|bibliographystyle)"
                              r"\*?\s*(?:\[[^\]]*\]\s*)?\{([^{}]+)\}")
            sites = []
            for file in sorted(set(loaded) | {main}):
                if not under(file, project) or file.suffix.lower() not in {".tex", ".ltx", ".sty", ".cls"} or not file.is_file():
                    continue
                source = visible(read(file))
                for use in uses.finditer(source):
                    if any(n.strip() in {name, str(Path(name).with_suffix(""))} for n in use[1].split(",")):
                        sites.append({"file": file.relative_to(project).as_posix(),
                                      "line": source.count("\n", 0, use.start()) + 1})
            lead["import_sites"] = sites
            if len(sites) == 1:
                lead.update(sites[0], location_basis="unique matching import in loaded project sources")
    return {"candidate": lead, "other_messages": [d["log_line"] for d in relevant if d is not lead],
            "note": "Confirm the candidate against its definition/import and original log."}


def bibliography_jobs(aux, bcf):
    if bcf.is_file():
        control = ET.parse(bcf)
        names = [n.text for n in control.iter() if n.tag.rsplit("}", 1)[-1] == "datasource" and n.text]
        return [("biber", aux.stem, digest(bcf), names)]
    files = list(aux_files(aux, aux.parent))
    jobs = []
    for path, raw in files:
        names = re.findall(r"\\bibdata\{([^}]+)\}", raw)
        if not names:
            continue
        job = path.relative_to(aux.parent).with_suffix("").as_posix()
        # A root bibliography also reads citations from its included children.
        content = "\n".join(text for _, text in files) if path == aux else raw
        sig = "\n".join(re.findall(r"\\(?:citation|bibdata|bibstyle)\{[^}]*\}", content))
        jobs.append(("bibtex", job, sig, [n.strip() for group in names for n in group.split(",")]))
    return jobs


def bib_source(name, work):
    name = name if name.lower().endswith(".bib") else name + ".bib"
    if (work / name).is_file():
        return True
    tool = shutil.which("kpsewhich")
    if tool:
        p = subprocess.run([tool, name], cwd=work, stdout=subprocess.PIPE,
                           stderr=subprocess.DEVNULL, timeout=5)
        return p.returncode == 0 and bool(p.stdout.strip())
    return False


def dependencies(fls, cwd, project):
    rows = []
    seen = set()
    if not fls.exists():
        return rows
    for line in read(fls).splitlines():
        if not line.startswith("INPUT "):
            continue
        path = (cwd / line[6:].strip()).resolve()
        if path in seen or not path.is_file():
            continue
        seen.add(path)
        local = under(path, project)
        if local and path.suffix.lower() in (".aux", ".log", ".bbl", ".out", ".toc", ".bcf"):
            continue
        if not local and path.suffix.lower() not in (".cls", ".sty", ".clo", ".def", ".fd", ".fmt", ".pfb", ".tfm", ".otf", ".ttf", ".map"):
            continue
        rows.append({"file": path.relative_to(project).as_posix() if local else str(path),
                     "project": local, "sha256": digest(path)})
    return rows


def bib_dependencies(blg, work, tree):
    if not blg.is_file():
        return []
    names = re.findall(r"(?:Database file #\d+:|The style file:)\s*(.+)$", read(blg), re.M)
    names += re.findall(r"Found BibTeX data source ['\"]([^'\"]+)['\"]", read(blg))
    rows = []
    lookup = shutil.which("kpsewhich")
    for name in sorted(set(n.strip() for n in names)):
        file = (work / name).resolve()
        if not file.is_file() and lookup:
            probe = subprocess.run([lookup, name], cwd=work, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, timeout=5)
            match = probe.stdout.decode("utf-8", "replace").strip()
            if match:
                file = (work / match).resolve()
        if file.is_file():
            local = under(file, tree)
            rows.append({"file": file.relative_to(tree).as_posix() if local else str(file),
                         "project": local, "sha256": digest(file)})
        else:
            rows.append({"reported_name": name, "note": "backend path not independently resolved"})
    return rows


def run_build(args, record, report):
    root = Path(args.project).resolve(strict=True)
    if not root.is_dir() or under(record, root):
        raise ValueError("record must be outside the source project")
    if args.main:
        main = (root / args.main).resolve(strict=True)
    else:
        choices = candidates(root)
        targets = [c for c in choices if c["root_hint"]] or [c for c in choices if not c["included"]]
        if len(targets) != 1:
            raise ValueError("Select --main; candidates: " + str(choices))
        main = root / targets[0]["main"]
    if not under(main, root) or not main.is_file():
        raise ValueError("main must belong to project")
    main_rel = main.relative_to(root)
    if args.recipe == "latexmk-ps" and args.engine:
        raise ValueError("latexmk-ps uses the template's latex/DVI/PS chain; omit --engine")
    engine = args.engine or ("latex" if args.recipe == "latexmk-ps" else incoming_engine(root, main_rel))
    cwd = (root / args.cwd).resolve() if args.cwd else main.parent
    if not cwd.is_dir() or not under(cwd, root):
        raise ValueError("Invalid --cwd")
    report.update(main=main_rel.as_posix(), cwd=cwd.relative_to(root).as_posix(), engine=engine,
                  recipe=args.recipe)
    tool = shutil.which(engine)
    if not tool:
        raise RuntimeError("Missing engine " + engine)
    tree = record / "project"
    if any(p.is_symlink() for p in root.rglob("*")):
        raise ValueError("Materialize project symlinks into a self-contained work copy first")
    shutil.copytree(root, tree, ignore=shutil.ignore_patterns(".git", "__pycache__"))
    work = tree / cwd.relative_to(root)
    stem = main.stem
    output_dir = (work / args.output_dir).resolve()
    if not under(output_dir, tree) or (args.recipe == "direct" and output_dir != work):
        raise ValueError("Use an in-project output directory with a latexmk recipe")
    def product(extension):
        return output_dir / (stem + extension)
    # Snapshot the bytes that will be compiled, before compilers write into the copy.
    report["source_files"] = {p.relative_to(tree).as_posix(): digest(p)
                              for p in sorted(tree.rglob("*")) if p.is_file()
                              and not p.name.endswith(TRANSIENT) and p.suffix.lower() not in {".log", ".out"}
                              and p != product(".pdf")}
    # xr/externaldocument may legitimately consume an author-supplied aux tree.
    external = set()
    for src in tree.rglob("*.tex"):
        for ext in re.findall(r"\\externaldocument\s*(?:\[[^\]]*\]\s*)?\{([^\\{}]+)\}", visible(read(src))):
            for folder in {work, src.parent}:
                p = (folder / (ext + ".aux")).resolve()
                if under(p, tree) and p.is_file():
                    external.update(f for f, _ in aux_files(p, p.parent))
    for f in tree.rglob("*"):
        if f.is_file() and f not in external and (f.name.endswith(TRANSIENT) or
                             (f.parent == output_dir and f.name in {stem + ext for ext in (".log", ".pdf", ".out", ".dvi", ".xdv")})):
            f.unlink()
    # Keep publisher outputs until the actual backend inputs are known.
    for extension in (".idx", ".ilg"):
        if product(extension).is_file():
            product(extension).unlink()
    for extension in (".glo", ".acn", ".glg", ".alg"):
        if product(extension).is_file():
            product(extension).unlink()
    env = dict(os.environ)
    if os.name == "nt" and args.recipe != "direct" and output_dir != work:
        # MSYS Perl may hand native BibTeX /c/... paths after latexmk changes directory.
        # Keep the original project search directory in native Windows syntax as well.
        for variable in ("BIBINPUTS", "BSTINPUTS"):
            env[variable] = work.as_posix() + os.pathsep + env.get(variable, "")
    started = time.monotonic()
    versions = {}
    def version(exe):
        if exe not in versions:
            try:
                v = subprocess.run([exe, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                   timeout=min(args.seconds, 30), env=env)
                lines = v.stdout.decode("utf-8", "replace").splitlines()
                identifier = re.compile(r"(?:MiKTeX-|^This is |^biber (?:version|\d)|TeX Live)", re.I)
                versions[exe] = ([line for line in lines if identifier.search(line)] or lines)[:2]
            except subprocess.TimeoutExpired:
                versions[exe] = ["Version probe timed out"]
    report.update(main=main_rel.as_posix(), cwd=cwd.relative_to(root).as_posix(), engine=engine,
                  versions=versions, source_date_epoch=env.get("SOURCE_DATE_EPOCH"), steps=[])
    version(tool)
    def step(command, extension, log_stem=None):
        i = len(report["steps"]) + 1
        label = "{:02d}-{}".format(i, Path(command[0]).stem)
        tick = time.monotonic()
        remaining = args.seconds - (tick - started)
        if remaining <= 0:
            raise TimeoutError("Build budget exhausted")
        timed_out = False
        try:
            proc = subprocess.run(command, cwd=work, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=remaining)
            out, code = proc.stdout, proc.returncode
        except subprocess.TimeoutExpired as exc:
            out, code, timed_out = exc.stdout or b"", None, True
        transcript = label + ".stdout.txt"
        (record / transcript).write_bytes(out)
        native = output_dir / ((log_stem or stem) + extension)
        log = transcript
        if native.is_file():
            log = label + extension
            shutil.copyfile(native, record / log)
        issues = diagnostics(read(record / log))
        if code != 0 and log != transcript:
            # Some engines emit file system and font-cache failures only on stderr.
            original = {d["message"] for d in issues}
            for diagnostic in diagnostics(read(record / transcript)):
                if diagnostic["message"] not in original:
                    diagnostic["transcript"] = transcript
                    issues.append(diagnostic)
        entry = {"command": command, "exit": code, "seconds": round(time.monotonic()-tick, 3),
                 "stdout": transcript, "log": log, "diagnostics": issues, "timeout": timed_out}
        report["steps"].append(entry)
        report["diagnostics"] = issues
        if code != 0:
            fls = product(".fls")
            loaded = [(work / line[6:].strip()).resolve() for line in read(fls).splitlines()
                      if line.startswith("INPUT ")] if fls.is_file() else []
            report["root_cause"] = cause(issues, tree, tree / main_rel, loaded)
        dump(record / "build.json", report)
        if code != 0:
            raise RuntimeError("Timeout" if timed_out else "Command failed; see " + log)
        return {d["kind"] for d in issues}
    main_arg = os.path.relpath(tree / main_rel, work)
    command = [tool, "-interaction=nonstopmode", "-file-line-error", "-halt-on-error",
               "-no-shell-escape", "-recorder"]
    if any("miktex" in s.lower() for s in versions[tool]):
        command.append("-disable-installer")
    command.append(main_arg)
    previous, signatures = None, {}
    pdf = product(".pdf")
    issues_by_job = {}
    report["provided_bibliographies"] = []
    touched_bibs = set()
    printed_index = False
    index_read = False
    if args.recipe != "direct":
        mk = shutil.which("latexmk")
        if not mk:
            raise RuntimeError("Missing latexmk for selected template recipe")
        flag = "-pdfps" if args.recipe == "latexmk-ps" else {
            "pdflatex": "-pdf", "xelatex": "-xelatex", "lualatex": "-lualatex"}[engine]
        native = [mk, flag, "-interaction=nonstopmode", "-file-line-error", "-halt-on-error", "-recorder"]
        if args.output_dir != ".":
            native.append("-outdir=" + args.output_dir)
        if args.bibliography == "supplied":
            native.append("-bibtex-")
        version(mk)
        kinds = step(native + [main_arg], ".log")
        transcript = read(record / report["steps"][-1]["stdout"])
        report["backend_runs"] = re.findall(r"(?im)^.*?applying rule ['`]([^'`]+)['`]", transcript)
        report["converged"] = "rerun" not in kinds
        for blg in sorted(output_dir.rglob("*.blg")):
            job = blg.relative_to(output_dir).with_suffix("").as_posix()
            touched_bibs.add(job)
            issues_by_job[("native", job)] = diagnostics(read(blg))
    for _ in range(args.passes if args.recipe == "direct" else 0):
        kinds = step(command, ".log")
        ran_backend = False
        for backend, job, signature, names in bibliography_jobs(product(".aux"), product(".bcf")):
            key = (backend, job)
            if signatures.get(key) == signature:
                continue
            signatures[key] = signature
            bbl = work / (job + ".bbl")
            if args.bibliography == "supplied" and not bbl.is_file():
                raise RuntimeError("Requested publisher bibliography is missing: " + job + ".bbl")
            if bbl.is_file() and (args.bibliography == "supplied" or
                                  (names and not any(bib_source(n, work) for n in names))):
                report["provided_bibliographies"].append({"job": job, "declared_databases": names,
                                                         "sha256": digest(bbl), "mode": args.bibliography})
                continue
            exe = shutil.which(backend)
            if not exe:
                raise RuntimeError("Missing bibliography backend " + backend)
            version(exe)
            step([exe, job], ".blg", job)
            touched_bibs.add(job)
            issues_by_job[key] = report["diagnostics"]
            ran_backend = True
        idx = product(".idx")
        index_missing = "No file " + stem + ".ind." in read(product(".log"))
        fls = product(".fls")
        index_read = fls.is_file() and any(
            (work / line[6:].strip()).resolve() == product(".ind")
            for line in read(fls).splitlines() if line.startswith("INPUT ") and line.endswith(".ind"))
        printed_index |= index_missing or index_read or args.index == "standard"
        if args.index != "off" and printed_index and idx.is_file() and idx.stat().st_size:
            signature = digest(idx)
            if signature != signatures.get(("makeindex", stem)):
                exe = shutil.which("makeindex")
                if not exe:
                    raise RuntimeError("Missing makeindex; use the template's required index recipe")
                if args.index == "auto" and any(list(tree.rglob("*" + ext)) for ext in (".ist", ".xdy")):
                    raise RuntimeError("Index style present; use the template recipe or explicitly choose --index standard")
                # MakeIndex has no portable --version; the .ilg identifies its version.
                step([exe, idx.name], ".ilg")
                versions[exe] = read(product(".ilg")).splitlines()[:1] if product(".ilg").exists() else []
                issues_by_job[("makeindex", stem)] = report["diagnostics"]
                signatures[("makeindex", stem)] = signature
                ran_backend = True
        glossary_units = re.findall(r"\\@newglossary\s*\{[^}]*\}\{([\w-]+)\}\{([\w-]+)\}\{([\w-]+)\}",
                                    read(product(".aux")) if product(".aux").is_file() else "")
        active_units = [(logext, out, product("." + src)) for logext, out, src in glossary_units
                        if product("." + src).is_file() and product("." + src).stat().st_size]
        if args.glossaries == "auto" and active_units:
            signature = [(src.name, digest(src)) for _, _, src in active_units]
            if signatures.get(("glossary", stem)) != signature:
                exe = shutil.which("makeglossaries")
                if not exe:
                    raise RuntimeError("Missing makeglossaries; use the template's glossary recipe")
                step([exe, stem], "." + active_units[0][0])
                for logext, out, _ in active_units:
                    if not product("." + out).is_file():
                        raise RuntimeError("Glossary tool did not create " + stem + "." + out)
                    if product("." + logext).is_file():
                        issues_by_job[("glossary", out)] = diagnostics(read(product("." + logext)))
                signatures[("glossary", stem)] = signature
                ran_backend = True
        if ran_backend:
            previous = None
            continue
        current = state(work, stem)
        if current == previous and "rerun" not in kinds:
            report["converged"] = True
            break
        previous = current
    report["dependencies"] = dependencies(product(".fls"), work, tree)
    report["external_aux_inputs"] = [{"file": p.relative_to(tree).as_posix(), "sha256": digest(p)}
                                     for p in sorted(external)]
    report["class_package_versions"] = [line.strip() for line in read(product(".log")).splitlines()
                                        if line.startswith(("Document Class:", "Package:"))]
    report["font_inputs"] = [item["file"] for item in report["dependencies"]
                             if Path(item["file"]).suffix.lower() in {".otf", ".ttf", ".pfb", ".tfm"}]
    report["bibliography_inputs"] = [item for job in sorted(touched_bibs)
                                     for item in bib_dependencies(output_dir / (job + ".blg"), work, tree)]
    report["diagnostics"] = report.get("diagnostics", []) + [d for ds in issues_by_job.values() for d in ds]
    if printed_index and (not product(".ind").is_file() or not index_read):
        report["diagnostics"].append({"kind": "index-output", "message": "Requested index not read by final TeX pass"})
    report["interface"] = interface(product(".aux"), report["dependencies"], tree)
    if args.bindings:
        checks = json.loads(Path(args.bindings).read_text(encoding="utf-8-sig"))
        if not isinstance(checks, list) or any(not isinstance(s, dict) or
                s.get("type", "object") not in {"object", "citation"} for s in checks):
            raise ValueError("--bindings expects an array of object or citation checks")
        report["bindings"] = expectations([s for s in checks if s.get("type") != "citation"], report["interface"])
        citations = [s for s in checks if s.get("type") == "citation"]
        if citations:
            dbs = {tree / d["file"] for d in report["bibliography_inputs"]
                   if d.get("project") and d["file"].lower().endswith(".bib")}
            bbls = {(work / line[6:].strip()).resolve() for line in read(product(".fls")).splitlines()
                    if line.startswith("INPUT ") and line.strip().lower().endswith(".bbl")}
            bbls = sorted(p for p in bbls if under(p, tree) and p.is_file())
            for spec in citations:
                report["bindings"].append(check_citation(spec, report["interface"], sorted(dbs), bbls, tree))
        if any(row["status"] != "match" for row in report["bindings"]):
            report["diagnostics"].append({"kind": "compatibility", "message": "Inspect expected object and call bindings"})
    if args.baseline:
        report["compatibility"] = compare(Path(args.baseline).resolve(strict=True), report["interface"])
        if report["compatibility"]["needs_review"]:
            report["diagnostics"].append({"kind": "compatibility", "message": "Inspect changes to objects, calls and loaded sources"})
    if not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
        raise RuntimeError("No fresh PDF")
    report.update(pdf=pdf.relative_to(record).as_posix(), pdf_sha256=digest(pdf))
    review = {"unresolved", "duplicate", "layout", "font", "backend-warning", "error", "missing-input",
              "index-entry", "index-output", "missing-product", "compatibility", "package-options"}
    report["status"] = ("ok" if report.get("converged") and
                        not any(d["kind"] in review for d in report["diagnostics"]) else "review")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="mode", required=True)
    modes.add_parser("inspect").add_argument("project")
    build = modes.add_parser("build")
    build.add_argument("project")
    build.add_argument("--main")
    build.add_argument("--engine", choices=ENGINES)
    build.add_argument("--recipe", choices=("direct", "latexmk", "latexmk-ps"), default="direct")
    build.add_argument("--output-dir", default=".", help="latexmk build directory relative to --cwd")
    build.add_argument("--bindings", help="JSON list of expected labels, semantic cues and optional calling contexts")
    build.add_argument("--index", choices=("auto", "standard", "off"), default="auto")
    build.add_argument("--glossaries", choices=("auto", "off"), default="auto")
    build.add_argument("--bibliography", choices=("auto", "supplied"), default="auto")
    build.add_argument("--baseline", help="compare against a converged original build.json")
    build.add_argument("--cwd", help="compile directory, relative to project; default: main's parent")
    build.add_argument("--record", required=True, help="fresh directory outside project")
    build.add_argument("--passes", type=int, default=6, choices=range(2, 11))
    build.add_argument("--seconds", type=int, default=150)
    args = parser.parse_args()
    if args.mode == "inspect":
        print(json.dumps(candidates(Path(args.project)), ensure_ascii=False, indent=2))
        return 0
    record = Path(args.record).resolve()
    if under(record, Path(args.project).resolve()):
        parser.error("record must be outside project")
    record.mkdir(parents=True, exist_ok=False)
    report = {"status": "running", "converged": False}
    try:
        run_build(args, record, report)
    except (OSError, ValueError, KeyError, ET.ParseError, RuntimeError, subprocess.SubprocessError) as err:
        report["status"] = "failed"
        report["error"] = str(err)
    dump(record / "build.json", report)
    print(report["status"], record / "build.json")
    return {"ok": 0, "review": 2, "failed": 1}[report["status"]]


if __name__ == "__main__":
    sys.exit(main())
