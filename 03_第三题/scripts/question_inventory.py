"""Freeze independent reader requirements and reconcile the published answers."""
from collections import defaultdict
from hashlib import sha256
import json
import re


NUMBERED = re.compile(r"^\s*(?:[-*]\s*)?(?:(Q\d+)\s*[:：.]|(\d+)[.)、])\s*(\S.*)$", re.I)
INTERROGATIVE = re.compile(r"[^。!?？！]+[?？]")
SPLIT = re.compile(r"\s*(?:[，、；]\s*(?=Rule\s+\d+|是否|能否|能把|又怎样|如何|应(?:该)?如何|为什么|哪些)|[，、；]?\s*并(?=说明|指出|解释|比较|给出|列出|标明|判断)|\b(?:and|or)\s+(?=how|why|what|whether|which|where|when))", re.I)
DIRECTIVE = re.compile(r"^(?:[-*]\s*)?(?:另(?:外)?(?:请|须|需|应)?\s*(?:说明|解释|列出|指出|比较|核对|判断|给出)|"
                       r"(?:还请|另外请|还要|并请|再请)\s*|(?:请\s*)?(?:比较|说明|指出|解释|判断|计算|列出|核对)|"
                       r"(?:also (?:explain|report|describe|compare|identify)|(?:please )?(?:compare|explain|calculate|identify))\b)", re.I)
POSSIBLE = re.compile(r"保留|覆盖|核查|补充|区分|辨别|限定|同时给|ensure|include|retain|state whether|in addition", re.I)
DELIVERY = re.compile(r"提交|交付|输出|deliver|submit|format", re.I)
OUTPUT_FILE = re.compile(r"\b[\w-]+\.(?:md|json|tsv|csv|pdf|png|docx|pptx|svg)\b", re.I)


def digest_object(data):
    return sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


def normalized(text):
    return " ".join(text.strip().rstrip("？?。.!！").casefold().split())


def task_rows(task):
    for number, raw in enumerate(task.splitlines(), 1):
        text = raw.strip()
        if not text or text.startswith("#"):
            continue
        item = NUMBERED.fullmatch(text)
        if item:
            yield item[1].upper() if item[1] else "Q" + item[2], item[3], number
        else:
            for match in re.finditer(r"[^。!?？！]+[。!?？！]?", text):
                sentence = re.sub(r"^(?:[-*]\s+|第[一二三四五六七八九十]+[，、：:]\s*)", "", match[0].strip())
                if sentence and (sentence.endswith(("?", "？")) or DIRECTIVE.match(sentence)):
                    yield None, sentence, number


def split_question(text):
    sentences = INTERROGATIVE.findall(text)
    if len(sentences) <= 1:
        sentences = [text]
    parts = [part.strip() for sentence in sentences for part in SPLIT.split(sentence.strip()) if part.strip()]
    return parts if len(parts) > 1 else []


def build_inventory(case, task, info, previous=None, additions=None):
    text = task.read_text(encoding="utf-8-sig") if info["task_sha256"] else ""
    previous = previous or {}
    old_rows = previous.get("questions", [])
    old = {normalized(row["text"]): row["id"] for row in old_rows}
    reserved = set(old.values())
    used, rows = set(), []
    sources = task_rows(text)
    explicit = next((k for k in ("questions", "reader_questions") if k in case), None)
    if explicit:
        material = case[explicit]
        entries = material.items() if isinstance(material, dict) else enumerate(material)
        structured = []
        for key, value in entries:
            item = value if isinstance(value, dict) else {"question": value}
            question = next((item[k] for k in ("question", "text", "prompt") if isinstance(item.get(k), str)), None)
            if not question:
                raise ValueError("missing question text in case." + explicit)
            id_ = item.get("id", item.get("question_id", key if isinstance(key, str) else None))
            structured.append((id_, question, "case.json#/%s/%s" % (explicit, key)))
        sources = [*structured, *sources]
    sources = list(sources)
    current_texts = {normalized(prompt) for _, prompt, _ in sources}
    kept = {key for text, key in old.items() if text in current_texts}
    by_text = {}
    for preferred, prompt, anchor in sources:
        identity = normalized(prompt)
        if not identity:
            continue
        location = task.name + ":L" + str(anchor) if isinstance(anchor, int) else anchor
        if identity in by_text:
            by_text[identity]["locations"].append(location)
            continue
        key = old.get(identity)
        if not key and preferred not in used and preferred not in kept:
            key = preferred
        if not key:
            key = next("Q%d" % n for n in range(1, len(used) + len(reserved) + 2)
                       if "Q%d" % n not in used | reserved)
        if key in used:
            raise ValueError("duplicate original question ID: " + str(key))
        used.add(key)
        rows.append({"id": key, "text": prompt, "location": location, "deliverable": "answer with sources or scoped uncertainty",
                     "locations": [location],
                     "parts": [{"id": "%s.%d" % (key, n), "text": part}
                               for n, part in enumerate(split_question(prompt), 1)]})
        by_text[identity] = rows[-1]
    scope = "full" if (case.get("scope") in {"full", "full_paper"} or
                      re.search(r"全篇|全文|整篇|whole paper|full[- ]paper", text, re.I)) else "focused"
    additions = additions or {}
    if additions:
        if additions.get("task_sha256") != info["task_sha256"]:
            raise ValueError("question-splits.json belongs to another task version")
        if additions.get("scope") == "full":
            scope = "full"
        positions = text.splitlines()
        for item in additions.get("items", []):
            line, quote = item["line"], item["quote"]
            if type(line) is not int or not 1 <= line <= len(positions) or not quote or quote not in positions[line-1]:
                raise ValueError("supplementary question requires an exact original quote and task line")
            key = item["id"]
            parent = item.get("parent")
            requirement = {"id": key, "text": item.get("text", quote), "quote": quote,
                           "location": task.name + ":L" + str(line),
                           "deliverable": item.get("deliverable", "answer with sources or scoped uncertainty")}
            if parent:
                row = next((r for r in rows if r["id"] == parent), None)
                if not row or key == parent:
                    raise ValueError("unknown or self-referential parent for " + key)
                existing = next((part for part in row["parts"] if part["id"] == key), None)
                if existing:
                    raise ValueError("supplementary part duplicates " + key)
                row["parts"].append(requirement)
            elif key not in used:
                rows.append(dict(requirement, parts=[]))
                used.add(key)
            else:
                raise ValueError("supplementary question duplicates " + key)
    for row in rows:
        row.setdefault("locations", [row["location"]])
        for part in row["parts"]:
            part.setdefault("location", row["location"])
            part.setdefault("deliverable", row["deliverable"])
            part["sha256"] = digest_object({k: v for k, v in part.items() if k != "location"})
        row["sha256"] = digest_object(dict(
            {k: v for k, v in row.items() if k not in {"location", "locations", "parts"}},
            parts=[part["sha256"] for part in row["parts"]]))
    covered = {loc for row in rows for loc in row["locations"]}
    by_location = defaultdict(list)
    for item in rows:
        for location in item["locations"]:
            by_location[location].append(normalized(item["text"]))
    proposals, delivery = [], []
    for line, raw in enumerate(text.splitlines(), 1):
        phrase = raw.strip()
        loc = task.name + ":L" + str(line)
        if not phrase or phrase.startswith("#"):
            continue
        if DELIVERY.search(phrase) and OUTPUT_FILE.search(phrase):
            files = [f for f in dict.fromkeys(OUTPUT_FILE.findall(phrase)) if f.casefold() not in {"case.json", "task.md"}]
            if files:
                delivery.append({"location": loc, "text": phrase, "files": files})
        # Review a free-form requirement at sentence granularity when it is
        # not already a captured question or a recognizable file declaration.
        for segment in re.split(r"(?<=[。！？?!])", phrase):
            segment = segment.strip()
            if (not segment or DELIVERY.search(segment) or not POSSIBLE.search(segment)
                    or (loc in covered and any(normalized(segment) == x for x in by_location[loc]))):
                continue
            if not any(part.get("quote", "") in segment for row in rows for part in row["parts"] if part.get("quote")):
                if not any(row.get("quote") and row["quote"] in segment for row in rows):
                    proposals.append({"id": "R-" + digest_object([loc, segment])[:12],
                                      "location": loc, "text": segment})
    return {"case_id": info["case_id"], "case_sha256": info["case_sha256"], "task_sha256": info["task_sha256"],
            "scope": scope, "questions": rows, "pending_requirements": proposals, "delivery_constraints": delivery}


def question_issues(inventory, index, ledger, review):
    errors, reused = [], defaultdict(list)
    expected = {item["id"]: item for item in inventory["questions"]}
    records = ledger.get("answers", [])
    answers = {a.get("id"): a for a in records}
    decisions = review.get("questions", {})
    claims = {c["id"]: c for c in ledger["claims"]}
    blocks = {b["id"] for b in index["blocks"]}
    if not expected:
        errors.append("No independent reader requirements; inventory the original task with question-splits.json")
    for item in inventory.get("pending_requirements", []):
        record = review.get("requirements", {}).get(item["id"], {})
        decision = record.get("decision")
        refs = record.get("questions", [])
        if (not record.get("reason") or decision not in {"covered", "outside_scope"} or
                (decision == "covered" and (not refs or any(key not in expected for key in refs)))):
            errors.append("%s: disposition needed for %s %s" % (item["id"], item["location"], item["text"]))
    if None in answers or len(answers) != len(records):
        errors.append("Every reader answer needs a unique inventoried ID")
    for key in sorted(set(expected) - answers.keys()):
        errors.append(key + ": missing reader answer from " + expected[key]["location"])
    for key in sorted(set(answers) - expected.keys(), key=str):
        errors.append(str(key) + ": answer ID is absent from the original inventory")

    def inspect(requirement, answer, decision):
        key = requirement["id"]
        status = answer.get("status", "answered")
        refs = answer.get("claims", [])
        if decision.get("decision") != "verified" or not decision.get("reason") or not decision.get("location"):
            errors.append(key + ": reader requirement has not been independently reread")
        if decision.get("question_sha256", requirement["sha256"]) != requirement["sha256"]:
            errors.append(key + ": previous review refers to a changed reader requirement")
        proof = digest_object({"answer": answer, "claims": [claims[r] for r in refs if r in claims]})
        if decision.get("answer_sha256", proof) != proof:
            errors.append(key + ": answer or evidence changed since its review")
        if status == "insufficient":
            if (not answer.get("gap") or not answer.get("scope") or not answer.get("searched")
                    or any(anchor not in blocks for anchor in answer["searched"])):
                errors.append(key + ": justified unknown requires searched original blocks, scope and reason")
        elif status != "answered" or not refs or any(ref not in claims for ref in refs):
            errors.append(key + ": reader requirement is pending, partial or unsupported")
        elif not requirement.get("parts"):
            reused[tuple(sorted({normalized(claims[ref]["text"]) for ref in refs}))].append((key, answer, decision))

    for key in expected.keys() & answers.keys():
        requirement, answer = expected[key], answers[key]
        decision = decisions.get(key, {})
        inspect(requirement, answer, decision)
        parts = {p["id"]: p for p in answer.get("parts", [])}
        for child in requirement["parts"]:
            cid = child["id"]
            if cid not in parts:
                errors.append(cid + ": missing individual coverage of compound question " + key)
                continue
            inspect(child, parts[cid], decisions.get(cid, decision.get("parts", {}).get(cid, {})))
    for group in reused.values():
        if len(group) < 2:
            continue
        replies = [normalized(answer.get("response", "")) for _, answer, _ in group]
        if not all(replies) or len(set(replies)) != len(replies) or not all(
                decision.get("shared_evidence_reason") for _, _, decision in group):
            errors.append(", ".join(key for key, _, _ in group) +
                          ": reuses the same claims without independently supported responses")
    return errors


def projection_issues(fields, inventory, ledger, review, views):
    """Reopen the actual answer locations, including custom contract mappings."""
    containers = []
    if "answers" in fields:
        containers.append(fields["answers"])
    for name in ("paper_card", "card"):
        if isinstance(fields.get(name), dict) and "questions" in fields[name]:
            containers.append(fields[name]["questions"])
    source = {a.get("id"): a for a in ledger.get("answers", [])}
    projected = {a.get("id"): a for a in views["answers"]}
    claims = {c["id"]: c["text"] for c in ledger["claims"]}
    errors = []
    for item in inventory["questions"]:
        key = item["id"]
        if key not in source:
            continue
        answer = source[key]
        for rows in containers:
            record = next((r for r in rows if isinstance(r, dict) and r.get("id") == key), None) if isinstance(rows, list) else None
            if not record or any(record.get(k) != projected[key].get(k) for k in
                                 ("status", "claims", "parts", "response", "gap", "scope", "searched", "sources")):
                errors.append(key + ": published question does not preserve its verified response and scope")
        if containers:
            continue
        pointer = review.get("projection", {}).get(key)
        data = {k: v for k, v in fields.items() if k not in {"case_id", "status", "changes", "sources", "evidence"}}
        try:
            if pointer:
                if not pointer.startswith("/"):
                    raise ValueError()
                for part in pointer[1:].split("/"):
                    name = part.replace("~1", "/").replace("~0", "~")
                    data = data[int(name)] if isinstance(data, list) else data[name]
        except (KeyError, ValueError, IndexError, TypeError):
            errors.append(key + ": invalid review.projection JSON pointer")
            continue
        body = json.dumps(data, ensure_ascii=False)
        target = answer.get("gap") if answer.get("status") == "insufficient" else answer.get("response")
        subanswers = answer.get("parts", [])
        if subanswers:
            targets = [part.get("response") or part.get("gap") or next(
                (claims[ref] for ref in part.get("claims", []) if ref in claims), "") for part in subanswers]
        else:
            targets = [target] if target else [claims[ref] for ref in answer.get("claims", []) if ref in claims]
        if (not targets or not all(t and json.dumps(t, ensure_ascii=False)[1:-1] in body for t in targets)):
            errors.append(key + ": locate the verified response in the actual result using review.projection")
    return errors
