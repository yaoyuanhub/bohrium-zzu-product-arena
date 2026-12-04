"""Locate manuscript and evidence spans and retain the identity of each report."""
import hashlib
import json
import re
from decimal import Decimal
from pathlib import Path


def read(path):
    return path.read_text(encoding="utf-8-sig")


def digest(path):
    with path.open("rb") as stream:
        sha = hashlib.sha256()
        for block in iter(lambda: stream.read(1048576), b""):
            sha.update(block)
        return sha.hexdigest()


def save(path, value):
    data = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    stage = path.with_name("." + path.name + ".new")
    stage.write_text(data, encoding="utf-8", newline="\n")
    stage.replace(path)


def locate(text, target, selector):
    if not isinstance(target, str) or not target:
        raise ValueError("empty anchor")
    hits = [m.start() for m in re.finditer(re.escape(target), text)]
    prefix, suffix = selector.get("prefix", ""), selector.get("suffix", "")
    hits = [i for i in hits if text[:i].endswith(prefix) and text[i + len(target):].startswith(suffix)]
    nth = selector.get("occurrence", 1 if len(hits) == 1 else 0)
    if not isinstance(nth, int) or not 1 <= nth <= len(hits):
        raise ValueError("missing or ambiguous anchor: " + target[:95])
    return hits[nth - 1]


class Sources:
    def __init__(self, base):
        self.base = base
        self.cache = {}
        self.hashes = {}

    def source(self, name):
        if name not in self.cache:
            path = self.base / name
            self.cache[name] = read(path)
            self.hashes[name] = digest(path)
        return self.cache[name]

    def proof(self, data):
        name, quote = data["file"], data["quote"]
        src = self.source(name)
        start = locate(src, quote, data)
        if not data.get("locator"):
            raise ValueError("evidence needs a page/section/record locator")
        if data.get("sha256", self.hashes[name]) != self.hashes[name]:
            raise ValueError("stale evidence snapshot: " + name)
        if "same_clause" in data:
            terms=data["same_clause"]
            if not isinstance(terms,list) or len(terms)<2 or any(not isinstance(t,str) or not t.strip() for t in terms):
                raise ValueError("same_clause requires explicit condition and result terms")
            clauses=re.split(r"[;；。!?！？]|(?<=[a-z\d])\.\s+(?=[A-Z])|\bwhereas\b|而对|相反",quote,flags=re.I)
            def exact(term,clause):
                number=r"(?<![\d.])"+re.escape(term)+r"(?!\d|\.\d)"
                return bool(re.search(number,clause)) if re.fullmatch(r"[+-]?\d+(?:\.\d+)?",term) else term.casefold() in clause.casefold()
            if not any(all(exact(t,c) for t in terms) for c in clauses):
                raise ValueError("condition and result are absent from a single selected evidence clause")
        table = data.get("table")
        if table:
            for key in ("row", "column", "value"):
                if not table.get(key):
                    raise ValueError("missing table " + key)
            for key in ("row", "column", "value", "unit", "footnote"):
                if key=="unit" and data.get("geometry"):
                    continue
                if table.get(key) and str(table[key]) not in quote:
                    raise ValueError("table " + key + " absent from selected block")
            # Bind the value to the intersection, not just to a number elsewhere in the excerpt.
            def cells(line):
                return [x.strip() for x in re.split(r"\s*\|\s*|\t+| {2,}",line.strip().strip("|").strip())]
            # Generated grid transcripts use a fixed delimiter and may have an empty corner header.
            rows = [line.split(" | ") if data.get("geometry") else cells(line) for line in quote.splitlines()]
            headers = [(i,row.index(table["column"])) for i,row in enumerate(rows) if row.count(table["column"])==1]
            matches = [(row,col) for i,col in headers for row in rows[i+1:]
                       if row and row[0]==table["row"] and col<len(row)]
            if len(matches)!=1 or matches[0][0][matches[0][1]]!=str(table["value"]):
                raise ValueError("ambiguous or incorrect row/column intersection; verify layout against original")
        result = dict(data, start=start, end=start+len(quote), sha256=self.hashes[name],
                      line=src.count("\n", 0, start)+1, prefix=src[max(0,start-24):start],
                      suffix=src[start+len(quote):start+len(quote)+24])
        if data.get("original"):
            original = self.base / data["original"]
            if not data.get("original_sha256") or digest(original) != data["original_sha256"]:
                raise ValueError("original source changed: " + str(original))
            self.hashes[data["original"]] = data["original_sha256"]
        if data.get("selected_field"):
            from structured import cards,select
            s=data["selected_field"]
            if not data.get("original"): raise ValueError("structured witness requires an original file")
            options=[c for c in cards(self.base/data["original"]) if c["location"]==s["record"]]
            if len(options)!=1 or select(options[0],s["field"],s["where"])!=s or options[0]["quote"]!=quote:
                raise ValueError("structured field does not match the original at its recorded coordinates")
        if data.get("page_image"):
            image=data["page_image"]
            if not data.get("original_sha256") or not data.get("page_box") or digest(self.base/image)!=data.get("page_image_sha256"):
                raise ValueError("visual witness is missing or has changed")
            self.hashes[image]=data["page_image_sha256"]
        if data.get("geometry"):
            geometry=json.loads(self.source(data["geometry"]))
            if not table or not data.get("original_sha256") or geometry["sha256"]!=data["original_sha256"] or geometry["transcript_sha256"]!=self.hashes[name]:
                raise ValueError("PDF table geometry does not match original PDF and transcription")
            matrix=geometry["matrix"]
            col=matrix[0].index(table["column"])
            row=next((i for i,values in enumerate(matrix[1:],1) if values[0]==table["row"]),None)
            if row is None or matrix[row][col]!=str(table["value"]):
                raise ValueError("cell coordinate differs from reviewed table")
            if table.get("unit"):
                unit=table["unit"]
                if not any(unit in str(v) for v in (matrix[0][col],matrix[row][0],matrix[row][col],geometry.get("caption",""))):
                    raise ValueError("unit missing from selected cell, headings and bound original caption")
                result["table_caption"]=geometry.get("caption","")
                result["caption_box"]=geometry.get("caption_box")
            cell=geometry["cells"][len(matrix[0])*row+col]
            result.update(page=geometry["page"],pdf_cell=cell["rect"],pdf_words=cell["words"])
        return result


def calculation(rule, proofs, claim):
    """Check exact decimal arithmetic and bind operands to their designated quotes."""
    vals = []
    for operand in rule["operands"]:
        index, literal = operand["proof"], str(operand["value"])
        if not isinstance(index, int) or not 0 <= index < len(proofs):
            raise ValueError("bad calculation evidence index")
        pattern = r"(?<![\d.])" + re.escape(literal) + r"(?![\d.])"
        if not re.search(pattern, proofs[index]["quote"]):
            raise ValueError("operand not found in evidence: " + literal)
        if proofs[index].get("table") and not re.search(pattern,str(proofs[index]["table"]["value"])):
            raise ValueError("operand differs from selected table cell")
        if proofs[index].get("selected_field") and not re.search(pattern,str(proofs[index]["selected_field"]["value"])):
            raise ValueError("operand differs from selected source field")
        vals.append(Decimal(literal))
    if len(vals) != 2:
        raise ValueError("calculation requires baseline and follow-up")
    a, b = vals
    if rule["kind"] == "percentage-points":
        value = b - a
    elif rule["kind"] == "relative-percent":
        if not a:
            raise ValueError("zero baseline")
        value = (b - a) * 100 / a
    else:
        raise ValueError("unknown calculation kind")
    if value.quantize(Decimal(1).scaleb(-rule.get("decimals", 2))) != Decimal(str(rule["result"])):
        raise ValueError("derived value differs from declared signed change")
    if not rule.get("claim_text") or rule["claim_text"] not in claim:
        raise ValueError("missing derived-value phrase in revised claim")
    phrase = rule["claim_text"]
    unit = (r"(?:percentage\s*points?|\bpp\b|个百分点)" if rule["kind"] == "percentage-points"
            else r"(?:%|％|percent\b|百分之)")
    numbers = [Decimal(s) for s in re.findall(r"-?\d+(?:\.\d+)?", phrase)]
    if abs(Decimal(str(rule["result"]))) not in [abs(n) for n in numbers] or not re.search(unit, phrase, re.I):
        raise ValueError("result number/unit differs from manuscript phrase")
    if value and (re.search(r"下降|降低|减少|decreas|declin|fell|drop|reduc",phrase,re.I) and value>0
                  or re.search(r"上升|增加|增长|提高|increas|rose|gain",phrase,re.I) and value<0):
        raise ValueError("direction of manuscript change contradicts the computed result")
    return dict(rule, computed=str(value))


def evidence_links(mark, aliases, sources, registry):
    links = []
    for link in mark.get("links", []):
        key = link["key"]
        canonical = aliases[key]
        previous=link.get("previous_key")
        if previous and (previous not in aliases or not link.get("version_reason")):
            raise ValueError("version reassignment needs the original key and a reason tied to this claim")
        basis = link["basis"]
        if basis not in ("direct", "partial", "indirect", "identity-only"):
            raise ValueError("unsupported relationship: " + basis)
        if not link.get("why"):
            raise ValueError("missing claim-specific contribution")
        proof_list = link.get("proofs", [link["proof"]] if "proof" in link else [])
        if not proof_list:
            raise ValueError("missing witness for " + key)
        verified = []
        eligible = set(registry.get(key, []) + registry.get(canonical, []))
        for proof in proof_list:
            if proof["file"] not in eligible:
                raise ValueError("evidence belongs to a different or unregistered report: " + key)
            if previous and aliases[previous]!=canonical and proof["file"] in registry.get(previous,[]):
                if proof.get("report_key")!=key:
                    raise ValueError("shared source snapshot must identify the revised report explicitly")
            verified.append(sources.proof(proof))
        result = {k:v for k,v in link.items() if k not in ("proof", "proofs", "calculation")}
        result.update(canonical=canonical, proofs=verified)
        if link.get("calculation"):
            result["calculation"] = calculation(link["calculation"], verified, mark["new"])
        links.append(result)
    return links

