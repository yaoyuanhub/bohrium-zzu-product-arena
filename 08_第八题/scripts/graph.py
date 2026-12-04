"""Checks for the evidence, literature comparison and scientific argument graph."""
from collections import Counter
from bisect import bisect_right
import json
import re

from primitives import (check_citations, check_metadata, check_value, citation_occurrences,
                        citation_registry, citation_tokens, load, local_file, manuscript_body,
                        norm, pointer_value, uncovered_signals)

TEXT_SUFFIXES = {".md", ".txt", ".csv", ".tsv", ".tex", ".bib", ".xml", ".html", ".yaml", ".yml", ".jsonl", ".rst"}


def source_text(path, selector, cache):
    if path not in cache:
        cache[path] = load(path) if path.suffix.lower() == ".json" else path.read_text(encoding="utf-8-sig")
    value = cache[path]
    if "pointer" in selector:
        if path.suffix.lower() != ".json":
            raise ValueError("JSON pointer requires a JSON source")
        value = pointer_value(value, selector["pointer"])
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False)
    if "page" in selector:
        pages = value.split("\f")
        page = selector["page"]
        if not 1 <= page <= len(pages):
            raise ValueError(f"page {page} outside extracted pages")
        value = pages[page - 1]
    if "lines" in selector:
        start, stop = selector["lines"]
        lines = value.splitlines()
        if not 1 <= start <= stop <= len(lines):
            raise ValueError("invalid source line range")
        value = "\n".join(lines[start - 1:stop])
    return value


def complete_evidence(ledger, input_root):
    """Fill only metadata scope and excerpts recoverable from a supplied original."""
    papers = {paper.get("id"): paper for paper in ledger.get("papers", [])}
    cache = {}
    for entry in ledger.get("evidence", []):
        scope = entry.get("scope", "")
        if entry.get("kind") == "metadata" and isinstance(scope, str) and not scope.strip():
            entry["scope"] = "Bibliographic identification only"
        if entry.get("quote", "") != "":
            continue
        location = entry.get("location", {})
        key = entry.get("id", "evidence entry")
        if not ("lines" in location or location.get("pointer")) or "extract" in location:
            raise ValueError(f"{key}: supply a quote or a precise locator in an original text or JSON file")
        paper = papers.get(entry.get("paper"), {})
        path = local_file(input_root, paper.get("path"))
        if path.suffix.lower() not in TEXT_SUFFIXES | {".json"}:
            raise ValueError(f"{key}: read the original binary or extract and supply its observed quote")
        quote = source_text(path, location, cache)
        if not quote.strip() or len(quote) > 1000:
            raise ValueError(f"{key}: choose a smaller nonempty original span or give an exact excerpt")
        entry["quote"] = quote


class ArgumentGraph:
    def __init__(self, data, input_root, work_root, status):
        self.data = data
        self.input = input_root
        self.work = work_root
        self.status = status
        self.mode = data["task_spec"]["mode"]
        self.errors = []
        self.review = []
        self.registry = {}
        self.cache = {}
        self.checked_evidence = set()
        self.papers = self.index(data["evidence_ledger"]["papers"], "papers")
        for work in {p["work"] for p in self.papers.values()}:
            self.index([{"id": work}], "works")
        self.evidence = self.index(data["evidence_ledger"]["evidence"], "evidence")
        self.claims = self.index(data["evidence_ledger"]["claims"], "claims")
        self.questions = self.index(data["research_brief"]["questions"], "questions")
        self.index(data["research_brief"]["statements"], "statements")
        matrix = data.get("comparison_matrix", {})
        self.axes = self.index(matrix.get("axes", []), "axes")
        self.groups = self.index(matrix.get("groups", []), "groups")
        self.gaps = self.index(data.get("gap_analysis", {}).get("gaps", []), "gaps")
        self.outline = self.index(data.get("argument_map", {}).get("outline", []), "outline")
        self.contributions = self.index(data.get("argument_map", {}).get("contributions", []), "contributions")

    def index(self, rows, namespace):
        result = {}
        for row in rows:
            key = row["id"]
            previous = self.registry.setdefault(key, namespace)
            if key in result or previous != namespace:
                self.errors.append(f"{namespace}: duplicate or reused ID {key}")
            result[key] = row
        return result

    def need(self, condition, message):
        if not condition:
            self.errors.append(message)

    def links(self, keys, table, at):
        found = []
        for key in keys:
            if key not in table:
                self.errors.append(f"{at}: unresolved ID {key}")
            else:
                found.append(table[key])
        return found

    def credit(self, keys, paper_ids, at):
        refs = self.links(keys, self.evidence, at)
        self.need(all(ref["paper"] in paper_ids for ref in refs),
                  f"{at}: evidence attributed to the wrong version or work")
        return refs

    def sources(self, manuscript=None, locations=None):
        paths, identities, versions = {}, {}, set()
        v4_sources, v4_anchors = {}, {}
        materials = set(self.data["task_spec"]["materials"])
        for material in materials:
            local_file(self.input, material)
        for pid, paper in self.papers.items():
            self.need(paper["path"] in materials, f"{pid}: source outside declared materials")
            paths[pid] = local_file(self.input, paper["path"])
            key = (paper["work"], paper["version"].strip().casefold())
            self.need(key not in versions, f"{pid}: duplicate work/version pair")
            versions.add(key)
            identifier = paper["doi_or_url"].strip().casefold()
            identifier = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", identifier)
            title_key = (norm(paper["title"]).casefold(),
                         tuple(norm(a).casefold() for a in paper["authors"]), paper["year"])
            for fingerprint in (title_key if paper["authors"] else None,
                                identifier if identifier.startswith("10.") else None):
                if fingerprint:
                    old = identities.setdefault(fingerprint, paper["work"])
                    self.need(old == paper["work"], f"{pid}: probable same work split into separate IDs")
            chain = {pid}
            parent = paper.get("supersedes")
            while parent:
                row = self.papers.get(parent)
                if not row or parent in chain or row["work"] != paper["work"]:
                    self.errors.append(f"{pid}: version relation missing, cyclic or crosses works")
                    break
                chain.add(parent)
                parent = row.get("supersedes")
            if paper["verification"] == "verified" and paper["origin"] not in {"target", "draft"}:
                self.need(bool(paper.get("metadata") and paper["authors"] and paper["year"] is not None
                               and paper["venue"] and paper["access"] != "catalogue"),
                          f"{pid}: verified bibliographic record needs metadata, identity and readable material")
            v4_sources[pid] = {**paper, "author": paper["authors"], "metadata_anchor": paper.get("metadata"),
                               "doi": identifier if identifier.startswith("10.") else None}
            if manuscript and paper.get("bib"):
                self.need(norm(paper["bib"]) in norm(manuscript), f"{pid}: bibliography entry missing")
        for eid, row in self.evidence.items():
            pid, location = row["paper"], row["location"]
            v4_anchors[eid] = {**row, "source": pid}
            if not self.links([pid], self.papers, eid):
                continue
            paper = self.papers[pid]
            if paper["access"] == "catalogue":
                self.need(row["kind"] == "metadata", f"{eid}: catalogue can only support metadata")
            if paper["access"] == "abstract":
                self.need(row["confidence"] != "high" or row["kind"] == "metadata",
                          f"{eid}: abstract-only substantive evidence cannot have high confidence")
            path = paths[pid]
            if "extract" in location:
                self.need(bool(location.get("page") or location.get("lines") or location.get("pointer")),
                          f"{eid}: an extracted quote needs a page, line range or pointer")
                path = local_file(self.work, location["extract"])
                self.review.append(f"{eid}: compare the extract with {paper['path']} at {location['where']}")
            if path.suffix.lower() not in TEXT_SUFFIXES | {".json"}:
                self.review.append(f"{eid}: inspect binary original at {location['where']} (unlocated by script)")
                continue
            if norm(row["quote"]) not in norm(source_text(path, location, self.cache)):
                self.errors.append(f"{eid}: excerpt absent at declared location")
            else:
                self.checked_evidence.add(eid)
        for pid, source in v4_sources.items():
            mid = source["metadata_anchor"]
            if mid:
                for anchor in self.credit([mid], {pid}, f"{pid}.metadata"):
                    self.need(anchor["kind"] == "metadata", f"{pid}: metadata link points to nonmetadata")
            check_metadata(pid, source, v4_anchors, self.errors, self.review)
        if manuscript is None:
            return
        registry = citation_registry(v4_sources, self.errors)
        for cid, claim in self.claims.items():
            refs = self.links(claim["evidence"], self.evidence, cid)
            span = norm(claim.get("span", ""))
            self.need(bool(span and span in norm(manuscript)), f"{cid}: draft span missing")
            if len(refs) != len(claim["evidence"]):
                continue
            self.need(any(row["kind"] != "metadata" for row in refs),
                      f"{cid}: substantive claim has metadata-only support")
            previous_reviews = []
            check_citations(cid, span, claim["evidence"], v4_anchors, registry, self.errors, previous_reviews)
            self.errors.extend(previous_reviews)
            for binding in claim.get("values", []):
                check_value(cid, binding, span, claim["evidence"], v4_anchors, self.errors)
            if self.status == "complete" and refs and not any(row["id"] in self.checked_evidence for row in refs):
                self.review.append(f"{cid}: all links need independent original-file inspection")
        body = manuscript_body(manuscript)
        if locations is not None and self.mode in {"full", "introduction", "related", "position"}:
            starts = sorted(locations.values())
            ends = {start: start + len(self.claims[cid]["span"]) for cid, start in locations.items()}
            outside = set()
            for start, end, style, token in citation_occurrences(body, registry):
                index = bisect_right(starts, start) - 1
                if index < 0 or end > ends[starts[index]]:
                    outside.add((body.count("\n", 0, start) + 1, style, token))
            for line, style, token in sorted(outside):
                self.errors.append(f"line {line}: citation outside evidence mapping ({style}): {token}")
        else:
            registered_claims = {token for row in self.claims.values()
                                 for token in citation_tokens(row.get("span", ""), registry)}
            for token in dict.fromkeys(citation_tokens(body, registry)):
                self.need(token in registered_claims, f"citation outside evidence mapping: {token[1]}")
        self.review.extend(uncovered_signals(manuscript, self.claims))

    def brief(self):
        required = self.mode in {"full", "introduction", "related", "position"} and self.status == "complete"
        self.need(not required or bool(self.questions), "research_brief: central question missing")
        statements = self.data["research_brief"]["statements"]
        if required and self.mode != "related":
            self.need(any(row["field"] == "method" and row["provenance"] == "target_original"
                          for row in statements), "research_brief: target study method or theory missing")
        for row in statements:
            self.links([row["question"]], self.questions, row["id"])
            refs = self.links(row["evidence"], self.evidence, row["id"])
            if row["provenance"] not in {"unverified", "inference"}:
                self.need(bool(refs), f"{row['id']}: attributed statement lacks evidence")
            if row["provenance"] == "target_original":
                self.need(all(self.papers.get(e["paper"], {}).get("origin") == "target" for e in refs),
                          f"{row['id']}: target fact cites a prior study")

    def comparison(self):
        if "comparison_matrix" not in self.data:
            return
        matrix = self.data["comparison_matrix"]
        self.links([matrix["question"]], self.questions, "comparison_matrix.question")
        decisions = {}
        for row in matrix["coverage"]:
            pid = row["paper"]
            self.links([pid], self.papers, "coverage")
            self.need(pid not in decisions, f"coverage: repeated {pid}")
            decisions[pid] = row["decision"]
        priors = {pid for pid, p in self.papers.items() if p["origin"] not in {"target", "draft"}}
        self.need(set(decisions) == priors, "coverage: declare exactly all prior/auxiliary records")
        grouped = set()
        for gid, group in self.groups.items():
            self.links([group["axis"]], self.axes, gid)
            rows = self.links(group["papers"], self.papers, gid)
            works = [p["work"] for p in rows]
            self.need(len(set(works)) == len(works), f"{gid}: duplicated study versions in one group")
            self.need(all(decisions.get(p["id"]) == "include" for p in rows),
                      f"{gid}: group contains an excluded or non-prior paper")
            pairs = set()
            for cell in group["cells"]:
                pair = (cell["paper"], cell["axis"])
                self.need(pair not in pairs, f"{gid}: duplicate comparison cell {pair}")
                pairs.add(pair)
                self.links([cell["axis"]], self.axes, f"{gid}.cell")
                self.need(cell["paper"] in group["papers"], f"{gid}: cell not a group member")
                refs = self.credit(cell["evidence"], {cell["paper"]}, f"{gid}.cell")
                self.need(cell["value"] is None or any(e["kind"] != "metadata" for e in refs),
                          f"{gid}: filled cell needs substantive evidence")
            self.need(all((pid, group["axis"]) in pairs for pid in group["papers"]),
                      f"{gid}: central comparison axis is missing a member")
            grouped.update(group["papers"])
        self.need(grouped == {pid for pid, decision in decisions.items() if decision == "include"},
                  "comparison_matrix: included studies and grouped studies differ")
        if self.status == "complete":
            self.need(bool(self.axes and self.groups), "comparison_matrix: missing comparison axis or groups")

    def challenge(self):
        for gid, gap in self.gaps.items():
            self.links([gap["question"]], self.questions, gid)
            groups = self.links(gap["groups"], self.groups, gid)
            prior = set(gap["closest_prior"])
            self.links(prior, self.papers, gid)
            self.need(prior <= {pid for group in groups for pid in group["papers"]},
                      f"{gid}: closest prior absent from associated comparison groups")
            support = self.links(gap["support"], self.evidence, f"{gid}.support")
            self.need(bool(gap["established"]) and
                      any(e["paper"] in prior and e["kind"] != "metadata" for e in support),
                      f"{gid}: closest prior needs an established finding with substantive evidence")
            self.links(gap["counterevidence"], self.evidence, f"{gid}.counterevidence")
            tested, contradictory = set(), set()
            verdicts = set()
            for check in gap["challenges"]:
                pid, verdict = check["paper"], check["verdict"]
                self.links([pid], self.papers, gid)
                tested.add(pid)
                verdicts.add(verdict)
                refs = self.credit(check["evidence"], {pid}, f"{gid}.challenge")
                self.need(verdict == "uncertain" or any(e["kind"] != "metadata" for e in refs),
                          f"{gid}: decisive challenge requires substantive evidence")
                if verdict in {"refutes", "limits"}:
                    contradictory.update(check["evidence"])
            self.need(prior <= tested, f"{gid}: closest prior not challenged")
            self.need(contradictory == set(gap["counterevidence"]),
                      f"{gid}: inconsistent counterevidence and challenge verdicts")
            state = gap["status"]
            self.need(state != "survives" or not verdicts.intersection({"refutes", "limits", "uncertain"}),
                      f"{gid}: unqualified survival conflicts with challenge verdict")
            self.need(state != "rejected" or "refutes" in verdicts,
                      f"{gid}: rejected gap needs a documented refutation")
            if state == "narrowed":
                self.need(bool(contradictory and gap.get("original_claim")) and
                          norm(gap["original_claim"]) != norm(gap["safe_claim"]),
                          f"{gid}: narrowed gap needs counterevidence and a changed proposition")
            self.need(bool(gap["safe_claim"].strip()) == (state in {"survives", "narrowed"}),
                      f"{gid}: safe claim required for a surviving gap only")
        if "gap_analysis" in self.data and self.status == "complete":
            self.need(bool(self.gaps), "gap_analysis: complete task requires a recorded positioning decision")

    def argument(self, manuscript_ready=False):
        for key, contribution in self.contributions.items():
            qid = contribution["question"]
            self.links([qid], self.questions, key)
            gaps = self.links([contribution["gap"]], self.gaps, key)
            self.need(all(gap["question"] == qid for gap in gaps), f"{key}: gap answers a different question")
            if gaps and gaps[0]["status"] in {"rejected", "unresolved"}:
                self.need(contribution["strength"] == "limited",
                          f"{key}: contribution should be bounded for a rejected or unresolved gap")
            methods = self.links(contribution["method"], self.evidence, f"{key}.method")
            results = self.links(contribution["result"], self.evidence, f"{key}.result")
            self.need(all(self.papers.get(e["paper"], {}).get("origin") == "target" for e in methods + results),
                      f"{key}: own contribution uses evidence from a prior study")
            self.need(all(e["kind"] in {"method", "theory"} for e in methods),
                      f"{key}: method mapping must point to method or theory evidence")
            self.need(all(e["kind"] in {"result", "theory"} for e in results),
                      f"{key}: result mapping must point to result or theorem evidence")
            self.need(contribution["level"] == "design" or bool(results),
                      f"{key}: claimed finding or theorem has no results")
            if contribution["level"] == "theorem":
                self.need(any(e["kind"] == "theory" for e in results), f"{key}: theorem source missing")
            refs = self.links(contribution["claims"], self.claims, key)
            if manuscript_ready:
                used = {eid for c in refs for eid in c["evidence"]}
                self.need(bool(refs) and bool(used.intersection(contribution["method"])),
                          f"{key}: no manuscript claim linked to the contribution method")
                self.need(contribution["level"] == "design" or bool(used.intersection(contribution["result"])),
                          f"{key}: no manuscript claim linked to the contribution result")
        roles = Counter()
        allowed = {"prior": self.papers, "comparison": self.groups, "gap": self.gaps,
                   "contribution": self.contributions, "method": self.evidence}
        for lid, row in self.outline.items():
            self.links([row["question"]], self.questions, lid)
            table = allowed.get(row["role"], self.registry)
            linked = self.links(row["links"], table, f"{lid}.{row['role']}")
            if row["role"] in allowed and self.status == "complete":
                self.need(bool(linked), f"{lid}: {row['role']} paragraph lacks a live argument link")
            refs = self.links(row["claims"], self.claims, lid)
            if manuscript_ready and row["role"] in {"comparison", "gap", "contribution"}:
                self.need(bool(refs), f"{lid}: paragraph has no mapped manuscript claims")
            if manuscript_ready and refs:
                cited = {eid for claim in refs for eid in claim["evidence"]}
                if row["role"] == "gap":
                    self.need(any(cited.intersection(gap["support"] + gap["counterevidence"]) for gap in linked),
                              f"{lid}: manuscript gap claims do not use its positioning evidence")
                if row["role"] == "comparison":
                    compared = {cell["paper"] for group in linked for cell in group["cells"]
                                if cited.intersection(cell["evidence"])}
                    total = {pid for group in linked for pid in group["papers"]}
                    if total:
                        self.need(len(compared) >= min(len(total), 2),
                                  f"{lid}: comparison claim must use evidence from the compared work")
            roles[row["section"], row["role"]] += 1
        if "argument_map" in self.data and self.status == "complete":
            if self.mode in {"full", "introduction"}:
                required = {"background", "problem", "prior", "gap", "goal", "method", "contribution"}
                missing = {role for role in required if not roles["introduction", role]}
                self.need(not missing, "argument_map: missing introduction roles " + ", ".join(sorted(missing)))
            if self.mode in {"full", "related"}:
                self.need(bool(roles["related", "comparison"]), "argument_map: related section has no comparisons")
            if self.mode in {"full", "introduction", "position"}:
                self.need(bool(self.contributions), "argument_map: contribution mapping missing")

    def run(self, manuscript=None, locations=None):
        self.sources(manuscript, locations)
        self.brief()
        self.comparison()
        self.challenge()
        self.argument(manuscript is not None)
        return self.errors, self.review
