"""Inspect, audit, or rebuild an editable TeX project in a fresh directory."""
import argparse
from collections import defaultdict
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET

import citations
import handoff
from tex_source import (BIBS, CITES, CLASSES, GENERATED, PACKAGES, REFS, Review,
                        dump, inventory, literal, load, magic, read, resolve, scan,
                        select, sha, tree, within, inspect)


ENGINES = ("pdflatex", "xelatex", "lualatex")
RECIPES = (".latexmkrc", "latexmkrc")
STABLE = {".aux", ".toc", ".out", ".lof", ".lot", ".nav", ".snm", ".bcf",
          ".bbl", ".idx", ".ind", ".glo", ".gls", ".acn", ".acr"}
RERUN = re.compile(r"rerun to get|please\s+(?:\(re\)run|rerun)|label\(s\) may have changed", re.I)
FINAL_ISSUE = re.compile(
    r"(?:LaTeX|Package \S+) Warning:.*(?:undefined|multiply defined)|"
    r"There were (?:undefined references|multiply-defined labels)|Overfull \\[hv]box", re.I)


def audit(root, graph):
    labels, bibitems = defaultdict(list), defaultdict(list)
    cmds = graph["commands"]
    for item in cmds:
        if item["type"] in ("label", "bibitem") and item["args"]:
            (labels if item["type"] == "label" else bibitems)[item["args"][0]].append(item)
    files = sorted({e["target"] for e in graph["include_edges"] if e["type"] in BIBS})
    bib = citations.collect(root, files)
    all_bib = {key: bib.get(key, []) + bibitems.get(key, []) for key in bib.keys() | bibitems.keys()}
    report = {key: graph[key] for key in ("main", "include_edges", "missing_inputs", "manual")}
    report.update(sources_scanned=sorted(graph["files"]), bibliography_files=files,
                  duplicate_labels={k: entries for k, entries in labels.items() if len(entries) > 1},
                  duplicate_bib_keys={k: entries for k, entries in all_bib.items() if len(entries) > 1},
                  undefined_refs=[], missing_keys=[])
    for item in cmds:
        kind = item["type"]
        if kind not in REFS | CITES:
            continue
        for key in citations.keys(item) or [""]:
            if key == "*" and kind == "nocite":
                continue
            if not literal(key):
                report["manual"].append(dict(item, key=key, reason="Dynamic reference key"))
            elif kind in REFS and key not in labels:
                field = "manual" if any(c["type"] == "externaldocument" for c in cmds) else "undefined_refs"
                report[field].append(dict(item, key=key, reason="No matching local label"))
            elif kind in CITES and key not in all_bib:
                report["missing_keys"].append(dict(item, key=key))
    flags = ("missing_inputs", "manual", "duplicate_labels", "duplicate_bib_keys", "undefined_refs", "missing_keys")
    report["status"] = "review" if any(report[key] for key in flags) else "checked"
    return report


def choose_engine(args, graph):
    requested = args.engine or magic(graph["files"][graph["main"]]).get("program")
    if requested:
        requested = requested.lower().strip()
        if requested not in ENGINES:
            raise ValueError(f"Unsupported explicit TeX engine: {requested}")
        return requested, "explicit --engine" if args.engine else "main-file TeX program directive"
    packages = {Path(x.strip()).stem for i in graph["commands"] if i["type"] in PACKAGES | CLASSES
                for value in i["args"] for x in value.split(",")}
    if "xeCJK" in packages:
        return "xelatex", "reachable xeCJK declaration"
    if packages & {"fontspec", "unicode-math", "ctex", "ctexart", "ctexrep", "ctexbook", "ctexbeamer"}:
        engine = next((e for e in ("xelatex", "lualatex") if shutil.which(e)), "xelatex")
        return engine, "reachable Unicode TeX dependency"
    return "pdflatex", "standard PDF LaTeX project"


def record_dir(requested, root):
    path = Path(requested).resolve()
    if path == root or path in root.parents:
        path = Path(tempfile.mkdtemp(prefix="tex-build-", dir=path))
    else:
        path.mkdir(parents=True, exist_ok=False)
    (path / ".tex-evidence-record").touch()
    (path / "logs").mkdir()
    return path


def source_paths(root, output_pdf, preserve=(), native_output_name=None):
    preserved = set(preserve)
    for path in tree(root):
        rel = path.relative_to(root).as_posix()
        generated = path.suffix in GENERATED or any(path.name.endswith(e) for e in (".run.xml", ".synctex.gz"))
        recipe_pdf = native_output_name and path.name == native_output_name and rel not in preserved
        if rel != output_pdf and not recipe_pdf and (not generated or rel in preserved):
            yield path


def kpse(relative, cwd):
    executable = shutil.which("kpsewhich")
    if executable:
        try:
            test = subprocess.run([executable, relative], cwd=cwd, capture_output=True, timeout=3)
            candidate = Path(os.fsdecode(test.stdout).strip())
            if test.returncode == 0 and candidate.is_file():
                return candidate.resolve()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def stop_job(process):
    if os.name == "nt":
        taskkill = shutil.which("taskkill")
        if taskkill:
            try:
                subprocess.run([taskkill, "/PID", str(process.pid), "/T", "/F"],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=5)


def diagnose(text, cwd, work, graph):
    file_line = re.search(r"(?m)^(.+?\.(?:tex|ltx|sty|cls|bib|aux)):(\d+):\s*(.+)", text)
    tex_error = re.search(r"(?m)^!\s*(.+)", text)
    hit = min((m for m in (file_line, tex_error) if m is not None), key=lambda m: m.start(), default=None)
    located = hit is not None and hit is file_line
    message = hit.group(3 if located else 1).strip() if hit else text.strip().split("\n")[-1][:500]
    tail = text[hit.end():hit.end() + 500] if hit else ""
    combined = message + " " + tail
    categories = [
        (r"permission denied|write18|access is denied|can.t write|sharing violation|拒绝访问|RegCreateKeyExW|CreateDirectoryW|Result:\s*5\b",
         "permission", "Use a writable isolated build directory and check file locks."),
        (r"fontspec error|font.*(?:cannot be found|not found|not loadable)|metric.*not found",
         "missing_font", "Locate the exact requested font, or use a template-approved substitute."),
        (r"File .* not found|I can.t find file|No such file|could not open",
         "missing_input", "Install the requested class/package or restore the exact declared input."),
        (r"undefined control sequence", "undefined_command", "Check the command spelling and defining package at this source line."),
        (r"option clash", "package_options", "Consolidate options before the package is first loaded."),
        (r"missing \$|extra \}|runaway argument|missing \}|ended by",
         "math_or_group", "Check delimiters and groups at and before the reported location."),
        (r"alignment tab|misplaced \\noalign", "alignment", "Check physical columns and escaped ampersands."),
        (r"perl", "missing_perl", "Make Perl available for the specified latexmk recipe."),
    ]
    code, fix = next(((code, fix) for pattern, code, fix in categories if re.search(pattern, combined, re.I)),
                     ("tex_error", "Read the first source diagnostic and its actual input chain."))
    result = {"code": code, "message": message, "recovery": fix}
    if located:
        path = (cwd / file_line[1]).resolve()
        result.update(file=path.relative_to(work).as_posix() if path.is_relative_to(work) else str(path),
                      line=int(file_line[2]))
    else:
        named = re.search(r"""[`'"]([^`'"]+\.(?:sty|cls|tex|pdf|bib))['"]""", combined)
        if named:
            stem = Path(named[1]).stem
            declarations = [i for i in graph["commands"] if any(
                Path(value.strip()).stem == stem for arg in i["args"] for value in arg.split(",")
                if literal(value.strip()))]
            if len(declarations) == 1:
                result.update(file=declarations[0]["file"], line=declarations[0]["line"])
    if result["code"] == "tex_error" and "fresh TeX installation" in text:
        result.update(code="uninitialized_distribution", message="TeX distribution requires initial setup",
                      recovery="Initialize a writable user configuration and package database for the installed TeX distribution.")
    return result


class Build:
    def __init__(self, args, root, cwd, graph):
        self.args, self.graph = args, graph
        self.record = record_dir(args.record, root)
        self.work = self.record / "project"
        self.main = graph["main"]
        self.cwd = self.work / cwd.relative_to(root)
        self.entry = (self.work / self.main).relative_to(self.cwd).as_posix() if (self.work / self.main).is_relative_to(self.cwd) else os.path.relpath(self.work / self.main, self.cwd)
        self.stem = Path(self.main).stem
        self.job = self.cwd / self.stem
        self.pdf = self.job.with_suffix(".pdf") if "." not in self.stem else self.cwd / (self.stem + ".pdf")
        self.deadline = time.monotonic() + args.seconds
        self.signatures = {}
        self.generated = {}
        self.engine = None
        self.report = {"status": "failed", "converged": False, "main": self.main,
                       "cwd": cwd.relative_to(root).as_posix(), "requested_recipe": args.recipe,
                       "steps": [], "diagnostics": [], "versions": {}, "source_files": {},
                       "pdf": None, "pdf_sha256": None, "dependencies": {}, "bindings": []}
        self.root = root
        self.original_cwd = cwd

    def named(self, ext):
        return self.job.parent / (self.job.name + ext)

    def prepare(self):
        keep = set(self.args.preserve)
        for name in keep:
            if not within(self.root, name).is_file():
                raise ValueError(f"Preserved input missing: {name}")
        for item in self.graph["commands"]:
            if item["type"] != "externaldocument" or not item["args"]:
                continue
            aux = resolve(self.root, self.original_cwd, self.root / item["file"], item["args"][0], ".aux")
            if aux:
                keep.add(aux.relative_to(self.root).as_posix())
        if self.args.bibliography == "supplied" or not any(c["type"] in BIBS for c in self.graph["commands"]):
            for rel in (self.named(".bbl").relative_to(self.work).as_posix(),):
                if (self.root / rel).is_file():
                    keep.add(rel)
        pdf_rel = self.pdf.relative_to(self.work).as_posix()
        native_output_name = self.pdf.name if self.args.recipe in {"latexmk", "latexmk-ps"} else None
        if native_output_name:
            for cmd in self.graph["commands"]:
                if cmd["type"] == "includegraphics" and cmd["args"]:
                    image = resolve(self.root, self.original_cwd, self.root / cmd["file"], cmd["args"][0], ".pdf")
                    if image and image.name == native_output_name:
                        keep.add(image.relative_to(self.root).as_posix())
        self.report.update(source_policy={"exclude_pdf": pdf_rel, "preserve": sorted(keep),
                                          "native_output_name": native_output_name},
                           preserved_inputs=sorted(keep))
        files = list(source_paths(self.root, pdf_rel, keep, native_output_name))
        self.report["source_files"] = inventory(self.root, files)
        for path in files:
            target = self.work / path.relative_to(self.root)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, target)
        for p in tree(self.root):
            if p.relative_to(self.root).as_posix() not in self.report["source_files"]:
                self.report.setdefault("excluded_files", []).append(p.relative_to(self.root).as_posix())
        for edge in self.graph["include_edges"]:
            if edge["type"] != "include":
                continue
            value = edge["args"][0].removesuffix(".tex")
            destination = (self.cwd / (value + ".aux")).resolve()
            if not destination.is_relative_to(self.work):
                raise ValueError(f"Include AUX would escape the isolated project: {value}")
            destination.parent.mkdir(parents=True, exist_ok=True)

    def issue(self, code, message, recovery=None):
        self.report["diagnostics"].append(dict(code=code, message=message, recovery=recovery))

    def run(self, command, name, logs=(), step_cwd=None, cap=None):
        executable = shutil.which(command[0])
        output = self.record / "logs" / (name + ".stdout.txt")
        started = time.monotonic()
        row = {"command": [executable or command[0], *command[1:]], "name": name,
               "cwd": str(step_cwd or self.cwd), "stdout": output.relative_to(self.record).as_posix(),
               "exit": None, "timeout": False, "log": None}
        try:
            with output.open("wb") as stream:
                if not executable:
                    row["error"] = f"Executable missing: {command[0]}"
                elif started >= self.deadline:
                    row["timeout"] = True
                    row["error"] = "Build deadline exhausted"
                else:
                    # Direct logging keeps live output available and avoids waiting for pipe
                    # handles inherited by the native recipe's child processes.
                    process = subprocess.Popen(row["command"], cwd=step_cwd or self.cwd,
                                               stdin=subprocess.DEVNULL, stdout=stream,
                                               stderr=subprocess.STDOUT, start_new_session=os.name != "nt")
                    remaining = max(0, self.deadline - time.monotonic())
                    try:
                        row["exit"] = process.wait(timeout=min(remaining, cap or remaining))
                    except subprocess.TimeoutExpired:
                        row["timeout"] = True
                        row["error"] = "Tool version probe timed out" if cap else "Build deadline exhausted"
                        stop_job(process)
                        row["terminated_exit"] = process.returncode
        except OSError as exc:
            row["error"] = str(exc)
        except subprocess.TimeoutExpired:
            row["error"] = "Timed out while stopping this build's process tree"
        finally:
            row["seconds"] = round(time.monotonic() - started, 3)
            native = []
            for log in logs:
                if log.is_file():
                    saved = output.parent / (name + "-" + log.name)
                    shutil.copyfile(log, saved)
                    native.append(saved.relative_to(self.record).as_posix())
            row["native_files"] = native
            row["log"] = native[0] if native else None
            self.report["steps"].append(row)
        return row, output.read_text(encoding="utf-8", errors="replace") if output.is_file() else ""

    def version(self, tool):
        if tool in self.report["versions"] or not shutil.which(tool):
            return
        flag = "-version" if tool in ("makeindex", "dvips") else "--version"
        row, out = self.run([tool, flag], "version-" + tool, cap=4)
        self.report["versions"][tool] = next((line.strip() for line in out.splitlines()
                                              if re.search(r"\d+\.\d+", line)), None)
        if row.get("error"):
            self.report["versions"][tool] = row["error"]

    def backend(self, tool, job, inputs, command, output, log, cwd=None, signature=None):
        key = (tool, job)
        files = [p for p in inputs if p and p.is_file()]
        stamp = (signature, tuple((str(p), sha(p)) for p in files))
        if self.signatures.get(key) == stamp:
            return False
        self.signatures[key] = stamp
        existed = output.is_file()
        if existed and output.relative_to(self.work).as_posix() not in self.report["preserved_inputs"]:
            output.unlink()
            self.generated.pop(output.resolve(), None)
        if not shutil.which(tool):
            self.issue("missing_backend", f"{tool} is needed for {job}",
                       f"Install {tool} and rebuild the same source tree.")
            return existed
        if tool not in {"biber", "bibtex", "makeindex"}:
            self.version(tool)
        row, text = self.run(command, tool + "-" + str(len(self.report["steps"])), (log,), cwd)
        self.tool_versions(handoff.decoded(log) if log.is_file() else text)
        valid = output.is_file() and output.stat().st_size > 0
        if row["exit"] != 0 or not valid:
            if output.relative_to(self.work).as_posix() not in self.report["preserved_inputs"]:
                output.unlink(missing_ok=True)
            code = "empty_backend_product" if row["exit"] == 0 else "backend_failure"
            detail = f"No nonempty {output.name} was generated" if row["exit"] == 0 else row.get("error") or text.strip()[-700:]
            self.issue(code, f"{tool} failed for {job}: {detail}",
                       "Check the archived backend log and its actual database, style or index inputs.")
            return existed
        self.generated[output.resolve()] = {"tool": tool, "sha256": sha(output),
                                            "inputs": [str(p) for p in files]}
        return True

    def biber_job(self, bcf):
        try:
            control = ET.parse(bcf).getroot()
        except ET.ParseError as exc:
            self.issue("bibliography_control", f"Incomplete Biber control: {exc}")
            return False
        sources = dict.fromkeys(e.text.strip() for e in control.iter()
                                if e.tag.split("}")[-1] == "datasource" and e.text and e.text.strip())
        databases, missing = [], []
        for name in sources:
            local = (self.cwd / name).resolve()
            if local.is_relative_to(self.work) and local.is_file():
                databases.append(local)
            else:
                missing.append(name)
        self.report["interface"]["biber_control"] = {
            "file": bcf.relative_to(self.work).as_posix(), "attributes": control.attrib,
            "datasources": list(sources), "resolved": [p.relative_to(self.work).as_posix() for p in databases],
        }
        unreadable = []
        for path in databases:
            try:
                with path.open("rb") as stream:
                    stream.read(1)
            except OSError:
                unreadable.append(str(path.relative_to(self.work)))
        if missing or unreadable:
            self.issue("bibliography_database", f"Biber databases not available: {missing}; unreadable: {unreadable}",
                       "Restore readable databases at the paths named in the BCF and rebuild from the project root.")
            product = self.named(".bbl")
            if product.resolve() in self.generated:
                product.unlink(missing_ok=True)
                self.generated.pop(product.resolve(), None)
                return True
            return False
        return self.backend("biber", self.stem, [bcf, *databases], ["biber", self.stem],
                            self.named(".bbl"), self.named(".blg"))

    def backends(self, aux_files, log):
        aux = self.named(".aux")
        bcf = self.named(".bcf")
        changed = False
        if self.args.bibliography != "supplied" and bcf.is_file():
            changed |= self.biber_job(bcf)
        elif self.args.bibliography != "supplied":
            for p in sorted(aux_files):
                text = handoff.decoded(p)
                if r"\bibdata" not in text:
                    continue
                control = []
                queue = [p]
                seen = set()
                while queue:
                    current = queue.pop()
                    if current in seen or current not in aux_files:
                        continue
                    seen.add(current)
                    for line in handoff.decoded(current).splitlines():
                        if line.startswith((r"\bibdata", r"\bibstyle", r"\citation")):
                            control.append(line)
                        include = re.match(r"\\@input\{([^{}]+)\}", line)
                        if include:
                            queue.append((self.cwd / include[1]).resolve())
                inputs = []
                for typ, names in re.findall(r"\\(bibdata|bibstyle)\{([^}]*)\}", "\n".join(control)):
                    for name in names.split(","):
                        local = self.cwd / (name + (".bib" if typ == "bibdata" else ".bst"))
                        inputs.append(local if local.is_file() else kpse(local.name, self.cwd))
                job = p.relative_to(self.cwd).with_suffix("").as_posix()
                changed |= self.backend("bibtex", job, inputs, ["bibtex", job],
                                        p.with_suffix(".bbl"), p.with_suffix(".blg"), signature="\n".join(control))
        idx = self.named(".idx")
        ind = self.named(".ind")
        printing = bool(re.search(r"No file .+\.ind\b|[(/\\].*?\.ind\b", log))
        if idx.is_file() and idx.stat().st_size and printing:
            style = within(self.work, self.args.index_style) if self.args.index_style else None
            custom = any(p.suffix in {".ist", ".xdy"} for p in tree(self.work))
            multi = "imakeidx" in log or "splitidx" in log
            if ind.relative_to(self.work).as_posix() in self.report["preserved_inputs"]:
                self.report["interface"]["index"] = "supplied"
            elif (custom or multi) and not style:
                self.issue("index_recipe", "Index style or multi-index package needs its template recipe.",
                           "Read the template recipe and specify it or use --index-style for one MakeIndex job.")
            else:
                command = ["makeindex", "-o", ind.name, "-t", self.named(".ilg").name]
                if style:
                    command.extend(["-s", os.path.relpath(style, self.cwd)])
                changed |= self.backend("makeindex", self.stem, [idx, style], command + [idx.name],
                                        ind, self.named(".ilg"))
        if aux.is_file() and r"\@newglossary" in handoff.decoded(aux):
            glossary_inputs = [p for p in (self.named(".glo"), self.named(".acn"))
                               if p.is_file() and p.stat().st_size]
            glossary_print = bool(re.search(r"No file .+\.(?:gls|acr)\b|[(/\\].*?\.(?:gls|acr)\b", log))
            if glossary_inputs and glossary_print:
                output = self.named(".gls") if self.named(".glo") in glossary_inputs else self.named(".acr")
                control = [line for line in handoff.decoded(aux).splitlines() if re.match(
                    r"\\(?:@newglossary|@istfilename|@glsorder|@xdylanguage|@gls@codepage)\b", line)]
                changed |= self.backend("makeglossaries", self.stem, glossary_inputs,
                                        ["makeglossaries", self.stem], output, self.named(".glg"),
                                        signature="\n".join(control))
        return changed

    def direct(self):
        engine = self.engine
        flags = ["-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "-recorder", "-no-shell-escape"]
        if "miktex" in str(shutil.which(engine)).lower():
            flags.insert(0, "--disable-installer")
        previous, final_text = None, ""
        for number in range(1, self.args.passes + 1):
            aux, fls, log = (self.named(ext) for ext in (".aux", ".fls", ".log"))
            # The stdout belongs to this invocation even if it cannot replace an old native log.
            log.unlink(missing_ok=True)
            fls.unlink(missing_ok=True)
            row, stdout = self.run([engine, *flags, self.entry], f"tex-{number}", (log, fls))
            final_text = handoff.decoded(log) if log.is_file() else stdout
            self.tool_versions(final_text)
            if row["exit"] != 0:
                diagnostic = diagnose(final_text + "\n" + stdout, self.cwd, self.work, self.graph)
                if row.get("error"):
                    diagnostic.update(message=row["error"], code="timeout" if row["timeout"] else "process_error")
                self.report["diagnostics"].append(diagnostic)
                return False, final_text
            _, _, aux_files = handoff.read_aux(aux, self.cwd, self.work)
            if self.backends(aux_files, final_text):
                previous = None
                continue
            _, outputs = handoff.recorder(fls, self.cwd)
            state_paths = {p for p in outputs if p.is_relative_to(self.work) and p.suffix in STABLE}
            state_paths |= aux_files | set(self.generated)
            state = inventory(self.work, sorted(p for p in state_paths if p.is_file()))
            if previous == state and not RERUN.search(final_text):
                self.report["converged"] = True
                break
            previous = state
        return True, final_text

    def native(self, recipe):
        choices = {"pdflatex": "-pdf", "xelatex": "-pdfxe", "lualatex": "-pdflua"}
        route = "-pdfps" if recipe == "latexmk-ps" else choices[self.engine]
        rc = [str(self.cwd / name) for name in RECIPES if (self.cwd / name).is_file()]
        if rc and not self.args.use_project_rc:
            self.issue("recipe_review", "Project latexmkrc discovered.",
                       "Read the case recipe and use --use-project-rc only for the approved configuration.")
            return False, ""
        command = ["latexmk", "-norc", *[word for p in rc for word in ("-r", p)], route,
                   "-interaction=nonstopmode", "-halt-on-error", "-file-line-error", "-recorder",
                   "-latexoption=-no-shell-escape"]
        if "miktex" in str(shutil.which(self.engine)).lower():
            command.append("-latexoption=--disable-installer")
        command.extend(["-e", f"$max_repeat={self.args.passes};", self.entry])
        self.report["interface"]["project_rc"] = [Path(p).relative_to(self.work).as_posix() for p in rc]
        row, stdout = self.run(command, recipe)
        self.tool_versions(stdout)
        files = list(tree(self.work))
        generated = sorted(p for p in files if p.name == self.pdf.name
                           and p.relative_to(self.work).as_posix() not in self.report["source_files"])
        if len(generated) == 1:
            self.pdf = generated[0]
        recorder_candidates = [p for p in files if p.name == self.stem + ".fls"
                               and (self.work / self.main).resolve() in handoff.recorder(p, self.cwd)[0]]
        if len(recorder_candidates) == 1:
            self.job = recorder_candidates[0].with_suffix("")
        log = self.named(".log")
        final_text = handoff.decoded(log) if log.is_file() else stdout
        self.tool_versions(final_text)
        archive = [self.named(ext) for ext in (".log", ".fls", ".fdb_latexmk")]
        backend_logs = [p for p in files if p.suffix in {".blg", ".ilg", ".glg"}]
        for path in backend_logs:
            native_text = handoff.decoded(path)
            self.tool_versions(native_text)
            ext, tool = ({".ilg": (".ind", "makeindex"), ".glg": (".gls", "makeglossaries")}
                         .get(path.suffix, (".bbl", "biber" if "This is Biber" in native_text else "bibtex")))
            product = path.with_suffix(ext)
            if product.is_file() and product.stat().st_size:
                self.generated[product.resolve()] = {"tool": tool, "sha256": sha(product),
                                                       "backend_log": path.relative_to(self.work).as_posix()}
            else:
                self.issue("empty_backend_product", f"Recipe has no nonempty {product.name}",
                           "Read the archive of the actual backend diagnostic.")
        row["native_files"] = []
        for number, path in enumerate([*archive, *backend_logs], 1):
            if path.is_file():
                saved = self.record / "logs" / f"{recipe}-{number}-{path.name}"
                shutil.copyfile(path, saved)
                row["native_files"].append(saved.relative_to(self.record).as_posix())
                if path == log:
                    row["log"] = saved.relative_to(self.record).as_posix()
        self.report["native_commands"] = [
            {"stdout_line": i, "command_text": line.strip()}
            for i, line in enumerate(stdout.splitlines(), 1) if re.match(r"^\s*Running ", line)
        ]
        if row["exit"] != 0:
            diagnostic = diagnose(final_text + "\n" + stdout, self.cwd, self.work, self.graph)
            if re.search(r"could not find (?:the )?script engine.*perl|perl.{0,40}(?:not found|not recognized)|"
                         r"required script interpreter.{0,40}perl", stdout, re.I | re.S):
                diagnostic = {"code": "missing_perl", "message": "latexmk could not start its Perl runtime",
                              "recovery": "Install Perl for the specified latexmk recipe."}
            elif diagnostic["code"] == "tex_error":
                for path in backend_logs:
                    note = re.search(r"(?im)^.*(?:couldn't open database file|"
                                     r"Data source .* not found|ERROR - ).*$", handoff.decoded(path))
                    if note:
                        diagnostic = {"code": "recipe_backend_failure", "message": note[0].strip(),
                                      "backend_log": path.relative_to(self.work).as_posix(),
                                      "recovery": "Check the database and the working directory of this backend command."}
                        break
            if row.get("error"):
                diagnostic["message"] = row["error"]
            self.report["diagnostics"].append(diagnostic)
            return False, final_text
        if len(generated) != 1 or len(recorder_candidates) != 1 or not log.is_file():
            self.issue("recipe_output_unverified",
                       f"Recipe produced {len(generated)} candidate PDFs and {len(recorder_candidates)} matching recorders.",
                       "Identify the requested job and actual recipe output directories before delivery.")
            return False, final_text
        self.report["converged"] = not RERUN.search(final_text)
        return True, final_text

    def tool_versions(self, text):
        for tool, pattern in {
            self.engine: r"(?m)^This is (?:pdfTeX|XeTeX|Lua(?:HB)?TeX)[^\r\n]*",
            "biber": r"This is Biber [0-9.]+",
            "bibtex": r"This is BibTeX[^\r\n]*",
            "makeindex": r"This is (?:makeindex|MakeIndex)[^\r\n]*",
            "biblatex": r"Package: biblatex [^\r\n]*",
            "latexmk": r"This is Latexmk[^\r\n]*",
        }.items():
            match = re.search(pattern, text)
            if match:
                self.report["versions"][tool] = match[0]

    def final_inputs(self):
        inputs, _ = handoff.recorder(self.named(".fls"), self.cwd)
        dep = {}
        for path in inputs:
            group = next((key for key, extensions in {
                "classes": {".cls"}, "packages": {".sty"}, "fonts": {".tfm", ".pfb", ".ttf", ".otf", ".map", ".enc", ".vf"},
                "bibliography": {".bbl", ".bib", ".bst"}, "indices": {".ind", ".gls", ".acr"},
                "sources": {".tex", ".ltx"}, "other_inputs": set()}.items() if path.suffix.lower() in extensions),
                         "other_inputs")
            file = path.relative_to(self.work).as_posix() if path.is_relative_to(self.work) else str(path)
            dep.setdefault(group, []).append(file)
        self.report["dependencies"] = dep
        for path in inputs:
            if path.is_relative_to(self.root) and not path.is_relative_to(self.work):
                self.issue("nonportable_source", f"Build read outside the staged source tree: {path}",
                           "Bundle the resource in the editable project and update its declaration.")
        self.report["backend_products"] = {
            p.relative_to(self.work).as_posix(): dict(data, loaded=p in inputs)
            for p, data in self.generated.items()}
        for path in self.generated:
            if path.suffix in {".ind", ".bbl"} and path not in inputs:
                self.issue("backend_output_unused", f"Final recorder did not load {path.name}",
                           "Check the final printing command and backend job path.")
        local = {p.relative_to(self.work).as_posix(): read(p) for p in inputs if p.is_relative_to(self.work)
                 and p.is_file() and p.suffix in {".tex", ".ltx", ".cls", ".sty"}}
        aux_root = self.named(".aux").parent
        labels, cite_map, _ = handoff.read_aux(self.named(".aux"), aux_root, self.work)
        hosts, calls = handoff.objects(local)
        self.report["objects"] = handoff.snapshot(hosts, calls, labels)
        if self.args.baseline:
            self.report["binding_changes"] = handoff.compare(load(self.args.baseline)["objects"], self.report["objects"])
        if self.args.bindings:
            actual_bib = set()
            # BibTeX/Biber load databases outside TeX; their own logs identify those inputs.
            backend_logs = [p for p in tree(self.work) if p.suffix == ".blg"]
            for log in backend_logs:
                content = handoff.decoded(log)
                for value in re.findall(r"Database file #\d+:\s*(.+?\.bib)\s*$|"
                                        r"Found BibTeX data source ['\"](.+?\.bib)['\"]", content, re.M):
                    name = next(part for part in value if part)
                    candidates = [(self.cwd / name).resolve(), (log.parent / name).resolve()]
                    for path in candidates:
                        if path.is_file() and path.is_relative_to(self.work):
                            actual_bib.add(path.relative_to(self.work).as_posix())
                            break
            bib = citations.collect(self.work, actual_bib)
            output = citations.printed_entries([p for p in inputs if p.suffix == ".bbl" and p.is_file()] +
                                               [self.work / p for p in local])
            for spec in load(self.args.bindings):
                result = (citations.verify(spec, calls, bib, output, cite_map) if spec.get("type") == "citation"
                          else handoff.verify(spec, hosts, calls, labels))
                self.report["bindings"].append(result)
        self.report["final_artifacts"] = {tag: p.relative_to(self.work).as_posix()
                                          for tag, p in (("pdf", self.pdf), ("log", self.named(".log")),
                                                         ("recorder", self.named(".fls")), ("aux", self.named(".aux")))
                                          if p.is_file()}
        return inputs

    def execute(self):
        try:
            self.report["interface"] = {"bibliography": self.args.bibliography}
            self.prepare()
            self.engine, reason = choose_engine(self.args, self.graph)
            recipe = "direct" if self.args.recipe == "auto" else self.args.recipe
            self.report.update(engine=self.engine, engine_reason=reason, recipe=recipe,
                               executables={self.engine: shutil.which(self.engine)})
            if not shutil.which(self.engine) and recipe != "latexmk-ps":
                self.issue("missing_engine", f"Selected engine unavailable: {self.engine}",
                           "Install the requested engine or obtain approval for a template-compatible alternative.")
                return
            if recipe == "direct" and any((self.cwd / rc).is_file() for rc in RECIPES):
                self.report["interface"]["recipe_note"] = "Direct build did not apply the project latexmkrc."
            if recipe == "direct":
                success, last = self.direct()
            else:
                success, last = self.native(recipe)
            if self.pdf.is_file():
                with self.pdf.open("rb") as stream:
                    is_pdf = stream.read(5) == b"%PDF-" and self.pdf.stat().st_size > 128
                if is_pdf:
                    self.report.update(pdf=self.pdf.relative_to(self.record).as_posix(), pdf_sha256=sha(self.pdf))
            self.final_inputs()
            self.report["final_warnings"] = [dict(line=i, text=line) for i, line in enumerate(last.splitlines(), 1)
                                             if FINAL_ISSUE.search(line) or RERUN.search(line)]
            if success and self.report["pdf"]:
                if not self.report["converged"]:
                    self.issue("not_converged", "Final auxiliary state or reference warnings did not settle.",
                               "Read the last log and resolve its reference/backend diagnostics.")
                review = (self.report["diagnostics"] or self.report["final_warnings"]
                          or any(i["status"] != "match" for i in self.report["bindings"]))
                self.report["status"] = "review" if review else "ok"
            elif not self.report["diagnostics"]:
                self.issue("no_pdf", "No fresh PDF was generated.")
        except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as exc:
            self.issue("build_error", str(exc))
        finally:
            dump(self.report, self.record / "build.json")


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for action in ("inspect", "audit", "build"):
        mode = sub.add_parser(action)
        mode.add_argument("project", type=Path)
        mode.add_argument("--cwd", default=".")
        mode.add_argument("--report", type=Path)
        if action != "inspect":
            mode.add_argument("--main")
        if action == "build":
            mode.add_argument("--engine", choices=ENGINES)
            mode.add_argument("--recipe", choices=("auto", "direct", "latexmk", "latexmk-ps"), default="auto")
            mode.add_argument("--record", required=True, type=Path)
            mode.add_argument("--passes", type=int, default=6)
            mode.add_argument("--seconds", type=float, default=150)
            mode.add_argument("--preserve", action="append", default=[])
            mode.add_argument("--bibliography", choices=("auto", "supplied"), default="auto")
            mode.add_argument("--use-project-rc", action="store_true")
            mode.add_argument("--index-style")
            mode.add_argument("--bindings", type=Path)
            mode.add_argument("--baseline", type=Path)
    args = parser.parse_args()
    try:
        root = args.project.resolve(strict=True)
        cwd = within(root, args.cwd).resolve()
        if not cwd.is_dir():
            raise ValueError("Requested build working directory does not exist")
        if args.action == "inspect":
            dump({"cwd": args.cwd, "candidates": inspect(root, cwd),
                  "recipes": [n for n in RECIPES if (cwd / n).is_file()]}, args.report)
            return 0
        graph = scan(root, cwd, select(root, cwd, args.main))
        if args.action == "audit":
            report = audit(root, graph)
            dump(report, args.report)
            return 0 if report["status"] == "checked" else 2
        if not (args.passes > 0 and args.seconds > 0):
            raise ValueError("--passes and --seconds must be positive")
        job = Build(args, root, cwd, graph)
        job.execute()
        summary = {"record": str(job.record / "build.json"), "status": job.report["status"],
                   "pdf": job.report["pdf"], "diagnostics": job.report["diagnostics"]}
        dump(summary, args.report)
        return {"ok": 0, "review": 2, "failed": 1}[job.report["status"]]
    except (OSError, ValueError, TypeError, KeyError) as exc:
        dump({"status": "failed", "error": str(exc)}, args.report)
        return 1


if __name__ == "__main__":
    raise SystemExit(cli())
