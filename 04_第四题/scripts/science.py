"""Deterministic claim diagnostics shared by both public build paths."""
import re
import unicodedata


class ClaimDiagnostic(ValueError):
    def __init__(self, risk, message, witnesses=(), next_step="", candidates=(), material=False):
        super().__init__(message)
        self.details = {
            "risk": risk,
            "locations": [{k: w[k] for k in ("id", "file", "locator", "start", "end") if k in w}
                         for w in witnesses],
            "next": next_step or "Re-read the located original and revise the draft.",
        }
        if candidates:
            self.details["candidates"] = list(candidates)
        self.material = material


MODAL = re.compile(
    r"\b(?:may|might|could|possibly|plausib\w+|suggest(?:s|ed)?|hypothes\w+|potential(?:ly)?)\b|可能|或许|推测|提示", re.I)
EFFECT = re.compile(r"\b(?:reduc\w+|decreas\w+|increas\w+|improv\w+|explain\w+|caus\w+|prevent\w+|affect\w+|account for)\b|减少|增加|降低|提升|解释|导致", re.I)
ASSOCIATION = re.compile(r"\b(?:correlat\w+|associat\w+|linked with)\b|相关|关联", re.I)
CAUSAL = re.compile(r"\b(?:caus(?:e|ed|es|ing)|led to|resulted in|produced)\b|导致|造成", re.I)
DESIGN_CAUSE = re.compile(r"\b(?:randomi[sz]\w*|controlled intervention|causally)\b|随机|干预", re.I)
NULL_EFFECT = re.compile(r"\b(?:no (?:statistically )?significant difference|did not detect (?:a |any )?(?:significant )?(?:\w+ )?difference|not statistically significant)\b|差异无统计学意义|无显著差异|未检出差异", re.I)
EQUIVALENCE = re.compile(r"\b(?:equivalent|equivalence|interchangeable)\b|等效", re.I)
ABSENCE = re.compile(r"\b(?:not (?:reported|measured|assessed|tested|evaluated)|outside the experiment|never conducted|did not (?:measure|assess|report|provide))\b|未报告|未测量|未测定", re.I)
REFUTATION = re.compile(r"\b(?:refut\w+|disprov\w+|ruled out|zero effect|has no effect)\b|证伪|排除|没有作用", re.I)
CITED_AUTHOR = re.compile(r"\b([A-Z][A-Za-zÀ-ž'’-]{1,30})\s+et\s+al[.]?(?:\s*\(\d{4}\))?\s+(?:reported|found|observed|showed|measured)\b")
NAMES = re.compile(r"\b(?:group|arm|cohort|channel|sensor)\s+([A-Z]\d*|\d+[A-Z]?)\b", re.I)
CONDITION = re.compile(
    r"\b(?:only (?:in|under|during|at)|restricted to)\s+(?:(?:the|a)\s+)?([^,.;:]{3,65})|"
    r"仅(?:在|限于)\s*([^，。；:]{2,30})", re.I)
TIME = re.compile(r"\b(?:week|day|month|year|phase|visit)\s+\d+\b", re.I)
WORDS = re.compile(r"[^\W\d_]+", re.UNICODE)
STOP = set("a an as at and by the of to in on for from was were is are be this that its with after before only vs "
           "than about may might could value finding reported result observed estimated median mean corrected".split())


def normal(text):
    return " ".join(unicodedata.normalize("NFKC", str(text)).casefold().split())


def tokens(text):
    return [t for t in WORDS.findall(normal(text)) if len(t) > 2 and t not in STOP]


def groups(text):
    return {normal(m[1]) for m in NAMES.finditer(text)}


def unit_context(row):
    required = " ".join(str(v) for k, v in row["qualifiers"].items()
                        if k in {"group", "arm", "cohort", "channel", "sensor", "population", "time", "setting", "endpoint", "comparator"})
    for key in ("group", "arm", "cohort", "channel", "sensor"):
        if key in row["qualifiers"]:
            required += " " + key + " " + str(row["qualifiers"][key])
    return required


def diagnosed(risk, issue, witnesses, next_step="", material=False):
    return ClaimDiagnostic(risk, issue, witnesses, next_step, material=material)


def text(witness):
    return witness.get("exact", witness.get("observed", ""))


def marked_modal(phrase):
    return MODAL.search(phrase) and EFFECT.search(phrase) and not re.search(
        r"\b(?:no evidence|no indication|did not|whether)\b", phrase, re.I)


def subject_conflict(row, support):
    stated = groups(row["subject"] + " " + unit_context(row))
    cited = groups(support)
    stated_times = {normal(m[0]) for m in TIME.finditer(row["statement"] + " " + unit_context(row))}
    cited_times = {normal(m[0]) for m in TIME.finditer(support)}
    return (stated and cited and stated.isdisjoint(cited)) or (
        stated_times and cited_times and stated_times.isdisjoint(cited_times))


def scientific_claim(row, works, original_clause):
    supports = [w for w in row["evidence"] if w["role"] == "support"]
    supporting = " ".join(text(w) for w in supports)
    context = " ".join(text(w) for w in row["evidence"] if w["role"] == "context")
    statement, relation = row["statement"], row["relation"]
    qualifiers = row["qualifiers"]
    combined = supporting + " " + context
    fixed, reviews = [], []
    tentative = bool(supports) and all(marked_modal(text(w)) or (
        EFFECT.search(text(w)) and marked_modal(original_clause(w))) for w in supports)
    if tentative and not MODAL.search(statement):
        raise diagnosed("hypothesis_strengthened", "Draft states a tentative effect as a certainty.", supports,
                        "Keep the modal wording and use interpretation=hypothesis.")
    if tentative and row["interpretation"] == "reported":
        previous = {"interpretation": row["interpretation"], "confidence": row["confidence"]}
        row["interpretation"] = "hypothesis"
        if row["confidence"] == "high":
            row["confidence"] = "moderate"
        fixed.append({"risk": "hypothesis_normalized", "old": previous,
                      "new": {"interpretation": row["interpretation"], "confidence": row["confidence"]},
                      "evidence": [w["id"] for w in supports],
                      "reason": "The cited authors and the draft use tentative effect language."})
    if (relation == "causes" or CAUSAL.search(statement)) and ASSOCIATION.search(supporting) and not DESIGN_CAUSE.search(combined):
        raise diagnosed("association_as_causation", "The cited result is an association without causal evidence.", supports,
                        "State the association or add the original causal design evidence.")
    if (relation == "equivalent_within" or EQUIVALENCE.search(statement)) and NULL_EFFECT.search(supporting) and not EQUIVALENCE.search(supporting):
        raise diagnosed("nonsignificance_as_equivalence", "Nonsignificance does not establish equivalence.", supports,
                        "Report the observed test result or cite the tested equivalence margin.")
    if ABSENCE.search(supporting) and REFUTATION.search(statement):
        raise diagnosed("absence_as_refutation", "An unmeasured or unreported endpoint cannot refute the effect.", supports)
    authors = {match[1] for phrase in (original_clause(w) for w in supports)
               for match in CITED_AUTHOR.finditer(phrase)}
    if authors:
        attributed = normal(qualifiers.get("attribution", "") or statement)
        if not all(re.search(r"\b" + re.escape(normal(author)) + r"\b", attributed) for author in authors):
            raise diagnosed("attribution_mismatch", "The quoted passage attributes the result to " + ", ".join(sorted(authors)), supports,
                            "Name the cited study and identify the material as secondary evidence.")
    if subject_conflict(row, combined):
        raise diagnosed("scope_mismatch", "Named groups or timepoints disagree between claim and evidence.", supports,
                        "Bind the same group, time and endpoint, with a header or methods anchor if needed.")
    comparator = re.compile(
        r"\b(?:group |arm )?([A-Z])\s+(?:(?:was|is)\s+)?(higher|lower|greater|smaller)\s+than\s+"
        r"(?:group |arm )?([A-Z])\b", re.I)
    comparison, asserted = comparator.search(supporting), comparator.search(statement)
    if comparison and asserted and comparison[1].upper() != comparison[3].upper() and {
            comparison[1].upper(), comparison[3].upper()} == {asserted[1].upper(), asserted[3].upper()}:
        def direction(match):
            return ((match[1].upper(), match[3].upper()) if match[2].lower() in {"higher", "greater"}
                    else (match[3].upper(), match[1].upper()))
        if direction(comparison) != direction(asserted):
            raise diagnosed("comparison_reversed", "Comparison reverses the source subject and reference.", supports)
    for match in CONDITION.finditer(supporting):
        phrase = next(v for v in match.groups() if v)
        term = tokens(phrase)
        grounded = set(tokens(statement + " " + str(qualifiers)))
        if term and term[0] not in grounded:
            reviews.append(diagnosed(
                "missing_condition", f"Recheck the source limitation {phrase!r}.", supports,
                "Record the source condition in the statement and qualifiers.", material=True))
    independent = {works[w["file"]] for w in supports}
    if len(independent) > 1 and not qualifiers.get("cross_study"):
        reviews.append(diagnosed(
            "cross_study_scope", "Support comes from multiple independent works.", supports,
            "Use one source for this claim or set cross_study with the explicit comparison and verify each source.", material=True))
    if re.search(r"\b(?:whereas|and|but)\s+(?:the\s+)?\w+(?:\s+\w+){0,2}\s+(?:was|were|increased|decreased)\b|；", statement, re.I):
        reviews.append(diagnosed("compound_claim", "Inspect for independent endpoints or propositions.", supports,
                                 "Split separately testable claims while keeping conditions and uncertainty attached."))
    return fixed, reviews
