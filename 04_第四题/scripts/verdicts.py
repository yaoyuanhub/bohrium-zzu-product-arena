"""Validate decisions against grounded references and inspected locations."""
from common import stable

ALIASES = {
    "supported":"supported","supports":"supported","支持":"supported",
    "narrow":"partially_supported","partially_supported":"partially_supported","部分支持":"partially_supported",
    "insufficient":"insufficient_evidence","insufficient_evidence":"insufficient_evidence","证据不足":"insufficient_evidence",
    "contradicted":"contradicted","contradiction":"contradicted","直接矛盾":"contradicted",
    "not_found":"not_found","未找到":"not_found",
    "undetermined":"undetermined","cannot_judge":"undetermined","无法判断":"undetermined",
}


def verify_entries(rows, local_ids, findings, index, aliases):
    output, errors = [], []
    compiled = {row["id"]:row for row in findings}
    for i, row in enumerate(rows,1):
        try:
            original, term, reason = (row[x] for x in ("given_claim","verdict","reason"))
            if not all(isinstance(value,str) and value.strip() for value in (original,term,reason)):
                raise ValueError("Provide the original statement, verdict and evidence-based reason")
            canonical = ALIASES.get(row.get("verdict_type",term).casefold())
            if not canonical:
                raise ValueError("For a custom verdict vocabulary provide a canonical verdict_type")
            refs = [local_ids.get(k[1:],k) if k.startswith("@") else k for k in row.get("claim_ids",[])]
            if any(cid not in compiled for cid in refs):
                raise ValueError("Verdict refers to an unknown or rejected claim")
            seen = []
            for scope in row.get("searched",[]):
                name = aliases.get(scope.get("file"),scope.get("file"))
                location = scope.get("locator")
                if name not in index["documents"] or location and location not in index["documents"][name]["blocks"]:
                    raise ValueError("Searched location must resolve in the indexed original")
                seen.append({"file":name,"locator":location})
            if canonical in {"supported","partially_supported","contradicted"} and not refs:
                raise ValueError("Positive or contradiction verdict needs an evidence-bearing claim")
            if canonical=="partially_supported" and not row.get("limits"):
                raise ValueError("Partial support requires the exact limitation")
            if canonical in {"not_found","insufficient_evidence","undetermined"} and not refs and not seen:
                raise ValueError("A verdict without evidence requires inspected locations")
            evidence = [w["id"] for cid in refs for w in compiled[cid]["evidence"]]
            output.append({"id":stable("V-",[original,term,refs,seen]),"given_claim":original,
                           "verdict":term,"verdict_type":canonical,"reason":reason,"limits":row.get("limits"),
                           "claim_ids":refs,"searched":seen,"evidence_refs":list(dict.fromkeys(evidence))})
        except (KeyError,TypeError,AttributeError,ValueError) as exc:
            errors.append({"at":f"state.verdicts[{i}]","error":str(exc),"next":"Check the decision against the requested vocabulary and source."})
    return output,errors
