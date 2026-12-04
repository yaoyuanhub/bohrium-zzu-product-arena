"""Bind polarity in explicit English-to-Chinese group statements."""

import re

from term_review import matches, relevant_terms, source_terms


SOURCE_SPLIT = re.compile(r"[;,!?]|\.(?=\s|$)|\b(?:but|whereas|and|yet)\b", re.I)
TARGET_SPLIT = re.compile(r"[，,。；;！？!?]|\.(?=\s|$)|但是|不过|然而|但|而")
GROUP_LABEL = r"([A-Za-z][0-9]{0,3}|[0-9]{1,3})"
SOURCE_GROUP = re.compile(r"group\s+" + GROUP_LABEL + r"(?![A-Za-z0-9_])", re.I)
TARGET_GROUP_PREFIX = re.compile(r"组\s*" + GROUP_LABEL + r"(?![A-Za-z0-9_])")
TARGET_GROUP_SUFFIX = re.compile(r"(?:第\s*)?" + GROUP_LABEL + r"\s*组")
# Explicit process statements are independent of a group's response or observation.
# Full matches keep qualifiers, pronouns and implicit subjects in the manual path.
SOURCE_PROCESS = re.compile(
    r"(?:(?:the\s+)?(?:measurements?|data\s+(?:collection|acquisition|logging)|recordings?|"
    r"sampling|calibration|experiments?|trials?|tests?|procedure)\s+"
    r"(?:continued|resumed|proceeded|went\s+on|started|stopped|ended|were\s+completed|was\s+completed)"
    r"(?:\s+as\s+planned)?)"
    r"|(?:the\s+)?(?:(?:room|ambient|laboratory)\s+temperature|temperature\s+in\s+the\s+room)\s+"
    r"(?:remained|stayed|was|held)\s+(?:stable|constant|unchanged|steady)",
    re.I,
)
TARGET_PROCESS = re.compile(
    r"(?:数据采集|数据记录|测量|记录|采样|校准|实验|试验|测试|流程)(?:按计划)?"
    r"(?:继续(?:进行)?|仍在进行|恢复(?:进行)?|开始(?:了)?|停止(?:了)?|结束(?:了)?|已完成|完成(?:了)?)"
    r"|(?:室温|室内温度|环境温度|实验室温度|房间里的温度)(?:始终|一直|仍)?(?:保持|维持|维持在)?"
    r"(?:稳定|平稳|恒定|不变)"
)
RULES = {
    "respond": (
        r"responded|did\s+respond|showed\s+a\s+response",
        r"did\s+not\s+respond|didn['’]t\s+respond|showed\s+no\s+response",
        r"(?:有)?(?:响应|反应|回应)(?:了)?|(?:作出|做出)了?(?:响应|反应|回应)",
        r"(?:未|没有)(?:作出|做出)?(?:响应|反应|回应)|无(?:响应|反应)",
    ),
    "observe_effect": (
        r"(?:did\s+observe|observed)\s+(?:an?\s+|the\s+)?effect",
        r"(?:did\s+not|didn['’]t)\s+observe\s+(?:an?\s+|the\s+|any\s+)?effect|observed\s+no\s+effect",
        r"(?:观察到|观测到|见到)了?(?:效应|效果)",
        r"(?:未|没有)(?:观察到|观测到|见到|见)(?:效应|效果)",
    ),
    "detect_signal": (
        r"(?:did\s+detect|detected)\s+(?:a\s+|the\s+)?signal",
        r"(?:did\s+not|didn['’]t)\s+detect\s+(?:a\s+|the\s+|any\s+)?signal|detected\s+no\s+signal",
        r"(?:检测到|探测到)了?信号",
        r"(?:未|没有)(?:检测到|探测到)信号",
    ),
}


def rules_for(column):
    return [(predicate, polarity, re.compile(patterns[column + offset], re.I))
            for predicate, patterns in RULES.items()
            for offset, polarity in enumerate(("positive", "negative"))]


SOURCE_RULES = rules_for(0)
TARGET_RULES = rules_for(2)


def subject(clause, glossary, target):
    text = clause if target else re.sub(r"^the\s+", "", clause, flags=re.I)
    hits = []
    for term in glossary:
        labels = [term["target"], *term["aliases"]] if target else source_terms(term)
        for hit in matches(text, labels, term["case_sensitive"]):
            if hit.start() == 0:
                hits.append((("glossary", term["term_id"]), hit))
    if not hits:
        patterns = (TARGET_GROUP_PREFIX, TARGET_GROUP_SUFFIX) if target else (SOURCE_GROUP,)
        for pattern in patterns:
            hit = pattern.match(text)
            if hit:
                hits.append((("identifier", f"group:{hit[1]}"), hit))
    if len(hits) == 1:
        key, hit = hits[0]
        return key, hit.group(), text[hit.end():].strip()
    return None


def bindings(text, glossary, target):
    splitter, rules = (TARGET_SPLIT, TARGET_RULES) if target else (SOURCE_SPLIT, SOURCE_RULES)
    process = TARGET_PROCESS if target else SOURCE_PROCESS
    result = {}
    for clause in (part.strip() for part in splitter.split(text) if part.strip()):
        if process.fullmatch(clause):
            continue
        head = subject(clause, glossary, target)
        if head is None:
            return None
        key, observed_name, statement = head
        if target and statement.startswith("则"):
            statement = statement[1:].lstrip()
        meanings = [(predicate, polarity) for predicate, polarity, rule in rules if rule.fullmatch(statement)]
        # Repeated subjects or unresolved predicates can qualify a nearby clause.
        if key in result or len(meanings) != 1:
            return None
        predicate, polarity = meanings[0]
        result[key] = {"predicate": predicate, "polarity": polarity, "clause": clause, "name": observed_name}
    return result


def compare_polarity(block, target, glossary):
    """Report opposite polarity only for fully aligned subjects and predicates."""
    applicable = relevant_terms(block, glossary)
    source = bindings(block["source"], applicable, target=False)
    if not source:
        return []
    translated = bindings(target, applicable, target=True)
    if translated is None or source.keys() != translated.keys() or any(
            left["predicate"] != translated[key]["predicate"] for key, left in source.items()):
        return []
    issues = []
    for key, left in source.items():
        right = translated[key]
        if left["polarity"] != right["polarity"]:
            issues.append({"code": "semantic_polarity_binding", "object_id": key[1], "object_basis": key[0],
                           "predicate": left["predicate"], "source_object": left["name"],
                           "target_object": right["name"], "source_clause": left["clause"],
                           "target_clause": right["clause"], "source_polarity": left["polarity"],
                           "target_polarity": right["polarity"]})
    return issues
