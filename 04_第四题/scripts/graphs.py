"""Local, unsigned nanopublication dataset. N-Quads uses one quad per line."""
import json
from compile_claims import stable_id

NP = "http://www.nanopub.org/nschema#"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
PROV = "http://www.w3.org/ns/prov#"
DCT = "http://purl.org/dc/terms/"
NS = "urn:bohrium:nanopub:field:"


def iri(value):
    return "<" + value + ">"


def lit(value):
    # JSON's escape sequences for control chars are legal N-Quads literal escapes.
    if not isinstance(value, str):
        value = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return json.dumps(value, ensure_ascii=False)


def export_nquads(result):
    lines = []
    metadata = {s["file"]:s for s in result["sources"]}
    for c in result["claims"]:
        cited = {e["file"]:metadata[e["file"]] for e in c["evidence"]}
        base = "urn:bohrium:nanopub:" + stable_id("", ["1.0", c, cited]) + "#"
        pub, head, assertion, provenance, info, stmt = [base + x for x in ("", "head", "assertion", "provenance", "pubinfo", "statement")]

        def quad(sub, pred, obj, graph):
            lines.append(f"{iri(sub)} {iri(pred)} {obj} {iri(graph)} .\n")

        quad(pub, RDF+"type", iri(NP+"Nanopublication"), head)
        for pred, obj in (("hasAssertion", assertion), ("hasProvenance", provenance), ("hasPublicationInfo", info)):
            quad(pub, NP+pred, iri(obj), head)
        quad(stmt, RDF+"type", iri(NS+"ScopedClaim"), assertion)
        for key in ("statement", "subject", "object", "interpretation"):
            quad(stmt, NS+key, lit(c[key]), assertion)
        quad(stmt, NS+"relation", iri(NS+c["relation"]), assertion)
        quad(stmt, NS+"qualifiers", lit(c["qualifiers"])+"^^"+iri(RDF+"JSON"), assertion)
        for e in c["evidence"]:
            enode = base + e["evidence_id"]
            snode = base + stable_id("src-", [e["file"], e["source_sha256"]])
            quad(assertion, PROV+"wasDerivedFrom", iri(snode), provenance)
            quad(assertion, NS+e["role"], iri(enode), provenance)
            quad(enode, PROV+"hadPrimarySource", iri(snode), provenance)
            quad(enode, NS+"selector", lit({k:v for k,v in e.items() if k != "role"})+"^^"+iri(RDF+"JSON"), provenance)
            quad(snode, NS+"bibliography", lit(cited[e["file"]])+"^^"+iri(RDF+"JSON"), provenance)
        quad(assertion, NS+"confidence", lit(c["confidence"]), provenance)
        quad(assertion, NS+"basis", lit(c["basis"]), provenance)
        quad(pub, DCT+"identifier", lit(c["claim_id"]), info)
        quad(pub, PROV+"wasGeneratedBy", iri("urn:bohrium:nanopub-evidence:1.0"), info)
    return "".join(dict.fromkeys(lines))

