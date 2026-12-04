"""Scope-local styles for common records. An explicit CSL uses Pandoc's citeproc."""
import itertools
import json
import re
import shutil
import subprocess
import tempfile
from collections import defaultdict
from pathlib import Path
from identity import year

GB_TYPES = {"article-journal":"J", "book":"M", "chapter":"M", "paper-conference":"C", "thesis":"D",
            "report":"R", "webpage":"EB/OL", "dataset":"DS", "standard":"S", "patent":"P",
            "manuscript":"Z"}
def family(a):
    return " ".join(x for x in (a.get("non-dropping-particle"), a.get("family")) if x) or a.get("literal","")


def name(a, apa):
    if a.get("literal"):
        return a["literal"]
    initials = " ".join("-".join(c[:1].upper() + ("." if apa else "") for c in w.split("-") if c)
                        for w in re.findall(r"[\w-]+",a.get("given","")))
    fam = family(a) if apa else family(a).upper()
    return (fam + ((", " if apa else " ") + initials if initials else "") +
            (", " + a["suffix"] if a.get("suffix") else ""))


def suffix(n):
    out = ""
    while n:
        n, r = divmod(n-1,26)
        out = chr(97+r) + out
    return out


def apa_edition(value):
    text=str(value or "").strip()
    if not text or text=="1":
        return ""
    if text.isdigit():
        n=int(text)
        ordinal="th" if 11<=n%100<=13 else {1:"st",2:"nd",3:"rd"}.get(n%10,"th")
        return text+ordinal+" ed."
    return text if re.search(r"ed(?:ition)?\.?$",text,re.I) else text+" ed."


def apa_editor(a):
    if a.get("literal"):
        return a["literal"]
    surname,_,initials=name(a,True).partition(", ")
    return " ".join(s for s in (initials,surname) if s)


def ranges(numbers):
    spans = []
    for _, group in itertools.groupby(enumerate(sorted(set(numbers))), lambda t:t[1]-t[0]):
        g = [x for i,x in group]
        spans.extend([str(g[0])+"–"+str(g[-1])] if len(g)>=3 else map(str,g))
    return ", ".join(spans)


def flat(nodes):
    value = ""
    for node in nodes:
        tag, c = node["t"], node.get("c")
        if tag in ("Space","SoftBreak","LineBreak"):
            value += " "
        elif tag in ("Str","Code"):
            value += c if tag=="Str" else c[1]
        elif tag in ("Cite","Span","Link"):
            value += flat(c[1])
        elif tag in ("Emph","Strong","Superscript","Subscript","SmallCaps","Quoted"):
            wrap = {"Emph":("*","*"), "Strong":("**","**"), "Superscript":("<sup>","</sup>"),
                    "Subscript":("<sub>","</sub>"), "Quoted":("“","”")}.get(tag,("",""))
            value += wrap[0] + flat(c[1] if tag=="Quoted" else c) + wrap[1]
        else:
            raise ValueError("unsupported citeproc output: " + tag)
    return value


def external_style(entries, groups, csl, work):
    pandoc = shutil.which("pandoc")
    if not pandoc or not csl.is_file():
        raise ValueError("specified CSL requires a readable style and Pandoc with citeproc")
    with tempfile.TemporaryDirectory(dir=work) as scratch:
        path = Path(scratch)/"records.json"
        ids = {key:"r"+str(i) for i,key in enumerate(entries)}
        path.write_text(json.dumps([dict(v,id=ids[k]) for k,v in entries.items()]), encoding="utf-8")
        md = []
        for i,group in enumerate(groups):
            parts = ["@" + ids[l["canonical"]] + (", " + l["locator"] if l.get("locator") else "") for l in group]
            md.append("SYNC" + str(i) + " [" + "; ".join(parts) + "]")
        result = subprocess.run([pandoc,"-f","markdown","-t","json","--citeproc","--bibliography",str(path),
                                 "--csl",str(csl)],input="\n\n".join(md),capture_output=True,encoding="utf-8",
                                timeout=45,check=True)
        marks, bib = {}, []
        back = {v:k for k,v in ids.items()}
        def visit(block):
            tag,c = block["t"],block.get("c")
            if tag=="Div":
                identifier = c[0][0]
                if identifier.startswith("ref-"):
                    lines = [flat(b["c"]) for b in c[1] if b["t"] in ("Para","Plain")]
                    bib.append((back[identifier[4:]]," ".join(lines)))
                else:
                    for child in c[1]:
                        visit(child)
            elif tag=="Para" and c[0]["t"]=="Str" and c[0]["c"].startswith("SYNC"):
                marks[int(c[0]["c"][4:])] = flat(c[1:]).strip()
        for block in json.loads(result.stdout)["blocks"]:
            visit(block)
        if len(marks)!=len(groups) or {k for k,v in bib}!=set(entries):
            raise ValueError("CSL did not produce every expected marker and entry")
        return [marks[i] for i in range(len(groups))],bib


def build(items, groups, style, issues, csl=None, work=None):
    keys = list(dict.fromkeys(l["canonical"] for group in groups for l in group))
    if not keys:
        return [], []
    if csl:
        return external_style({k:items[k] for k in keys}, groups, csl, work)
    if style not in ("gb2015","numeric","superscript","apa7","footnote"):
        raise ValueError("unknown style; supply the requested CSL")
    apa = style=="apa7"
    nums = {k:i+1 for i,k in enumerate(keys)}
    authors = {k:[family(a) for a in items[k].get("author",[])] or [items[k].get("title") or k] for k in keys}
    def sort_key(k):
        by=tuple((family(a).casefold(),a.get("given","").casefold()) for a in items[k].get("author",[]))
        return by or tuple((n.casefold(),"") for n in authors[k]), year(items[k]), items[k].get("title","").casefold(), k
    ordered = sorted(keys, key=sort_key) if apa else keys
    years = {k:year(items[k]) or "n.d." for k in keys}
    clusters = defaultdict(list)
    for k in ordered:
        clusters[(tuple(name(a,True) for a in items[k].get("author",[])) or tuple(authors[k]), years[k])].append(k)
    if apa:
        for same in clusters.values():
            if len(same)>1:
                for i,k in enumerate(same,1):
                    years[k] += ("-" if years[k]=="n.d." else "") + suffix(i)
    def short(k):
        a = list(authors[k])
        first=items[k].get("author",[])[:1]
        if first and first[0].get("given") and any(
            items[j].get("author") and authors[j][0]==a[0] and
            items[j]["author"][0].get("given") and
            items[j]["author"][0]["given"]!=first[0]["given"] for j in keys if j!=k):
            a[0]=name(first[0],True).partition(", ")[2]+" "+a[0]
        if len(a)<3:
            return " & ".join(a)
        n = 1
        rivals = [authors[j] for j in keys if j!=k and authors[j]!=a and years[k]==years[j] and authors[j][0]==a[0]]
        while n<len(a) and any(r[:n]==a[:n] for r in rivals):
            n += 1
        return ", ".join(a[:n]) + ", et al." if n>1 and n<len(a)-1 else (a[0]+" et al." if n==1 else ", ".join(a[:-1])+", & "+a[-1])
    entries = []
    for k in ordered:
        row=items[k]
        a = [name(x,apa) for x in row.get("author",[])]
        title = row.get("title") or "[title unavailable]"
        journal,vol,issue,page = [str(row.get(f) or "") for f in ("container-title","volume","issue","page")]
        page = page or str(row.get("number") or "")
        typ = row.get("type","")
        for f,missing in [("title",not row.get("title")),("author",not a),("issued",not year(row))]:
            if missing:
                issues.append(dict(type="missing-field",key=k,field=f))
        tail = "https://doi.org/"+row["DOI"] if row.get("DOI") else row.get("URL","")
        vi = vol + ("("+issue+")" if issue else "")
        pages = page.replace("--","–").replace("-","–")
        if apa:
            if len(a)>20:
                by=", ".join(a[:19])+", … "+a[-1]
            elif len(a)>1:
                by=", ".join(a[:-1])+", & "+a[-1]
            else:
                by="".join(a)
            head = (by + ("" if by.endswith(".") else ".") + " (" + years[k] + "). " + title.rstrip(".") + ". "
                    if by else title.rstrip(".") + ". (" + years[k] + "). ")
            if typ=="article-journal":
                locator=pages if row.get("page") else ("Article "+pages if pages else "")
                pub = ("*"+journal+"*" if journal else "") + (", *"+vol+"*" if vol else "") + ("("+issue+")" if issue else "") + (", "+locator if locator else "")
            elif a and typ in ("book","report") and row.get("publisher"):
                info=apa_edition(row.get("edition")) if typ=="book" else ("Report No. "+str(row["number"]) if row.get("number") else "")
                head=by.rstrip(".")+". ("+years[k]+"). *"+title.rstrip(".")+"*"+(" ("+info+")" if info else "")+". "
                pub="" if row["publisher"]==by else row["publisher"]
            elif a and typ in ("chapter","paper-conference") and all(row.get(f) for f in ("editor","container-title","publisher")):
                editors=[apa_editor(x) for x in row["editor"]]
                ed=editors[0] if len(editors)==1 else (", ".join(editors[:-1])+(", & " if len(editors)>2 else " & ")+editors[-1])
                info=", ".join(filter(None,[apa_edition(row.get("edition")),("pp. "+pages if pages else "")]))
                pub="In "+ed+(" (Ed.), " if len(editors)==1 else " (Eds.), ")+"*"+journal+"*"+(" ("+info+")" if info else "")+". "+row["publisher"]
            else:
                pub = ". ".join(filter(None, [journal,row.get("publisher")]))
                issues.append(dict(type="style-review",key=k,reason="verify non-journal APA punctuation, italics and roles or provide CSL"))
            entry = head + (pub.rstrip(".") + ". " if pub else "") + tail
        else:
            chinese = bool(re.search(r"[\u3400-\u9fff]", "".join(a)))
            by = ", ".join(a[:3]) + ((", 等" if chinese else ", et al.") if len(a)>3 else "")
            tag = GB_TYPES.get(typ,"Z")
            if typ=="article-journal":
                pub = ", ".join(filter(None,[journal,year(row),vi])) + (": "+pages if pages else "")
            elif typ in ("book","chapter","paper-conference","report") and row.get("publisher") and row.get("publisher-place") and (typ in ("book","report") or journal):
                is_part=typ in ("chapter","paper-conference")
                eds=", ".join(name(x,False) for x in row.get("editor",[]))
                host=((eds+". " if eds else "")+journal+". ") if is_part else ""
                edition=str(row.get("edition") or "")
                edition=(edition+"版" if edition.isdigit() and re.search(r"[\u3400-\u9fff]",title) else edition+" ed." if edition.isdigit() else edition)
                pub=host+(edition.rstrip(".")+". " if edition and edition not in ("1版","1 ed.") else "")+row["publisher-place"]+": "+row["publisher"]+", "+year(row)+(": "+pages if is_part and pages else "")
            else:
                publication_place=": ".join(filter(None,[row.get("publisher-place"),row.get("publisher")]))
                pub = ", ".join(filter(None,[journal,publication_place,year(row),pages]))
                issues.append(dict(type="style-review",key=k,reason="verify non-journal GB type, medium, roles and date or provide CSL"))
            entry = (by.rstrip(".")+". " if by else "")+title.rstrip(".")+"["+tag+"]. "+pub.rstrip(".")+"."
            if typ in ("chapter","paper-conference") and row.get("publisher") and row.get("publisher-place") and journal:
                entry=entry.replace("["+tag+"]. ","["+tag+"]//",1)
            if tail:
                entry += " "+tail
            if style!="footnote":
                entry = "["+str(nums[k])+"] "+entry
        entries.append((k,entry.strip()))
    bib = dict(entries)
    marks = []
    for group in groups:
        found = list(dict.fromkeys((l["canonical"],l.get("locator","")) for l in group))
        if apa:
            cited=[]
            last=None
            for k,loc in sorted(found,key=lambda x:sort_key(x[0])):
                signature=tuple(name(a,True) for a in items[k].get("author",[])) or (k,)
                date=years[k]+(", "+loc if loc else "")
                if last==signature and not loc:
                    cited[-1]+=", "+date
                else:
                    cited.append(short(k)+", "+date)
                last=signature if not loc else None
            marker = "("+"; ".join(cited)+")"
        elif style=="footnote":
            marker = "; ".join(bib[k]+(", "+loc if loc else "") for k,loc in found)
        else:
            contents = ("; ".join(str(nums[k])+(", "+loc if loc else "") for k,loc in found)
                        if any(loc for k,loc in found) else ranges(nums[k] for k,loc in found))
            marker = "["+contents+"]"
            if style=="superscript":
                marker="<sup>"+marker+"</sup>"
        marks.append(marker)
    return marks,entries

