"""Loss-aware editable projections, native references and optional Office rendering."""
import copy
import html
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree
from evidence import read
from identity import year


def projection(path):
    if path.suffix.lower() != ".docx":
        return read(path), []
    import word_blocks as wb
    rows=[]
    with ZipFile(path) as z:
        for part in sorted(wb.doc_parts(z),key=lambda n:(n!="word/document.xml",n)):
            for i,p in enumerate(wb.paragraphs(wb.xml(z,part))):
                rows.append((part,i,wb.paragraph_text(p)))
    return "\n".join(r[2] for r in rows),rows


def protected_ranges(path,rows):
    import word_blocks as wb
    start=0
    protected=[]
    with ZipFile(path) as z:
        trees={part:wb.paragraphs(wb.xml(z,part)) for part in wb.doc_parts(z)}
        for part,i,content in rows:
            p=trees[part][i]
            complex_block=any(c.tag not in (wb.w("pPr"),wb.w("r")) for c in p) or any(
                child.tag not in (wb.w("rPr"),wb.w("t")) for run in p.findall(wb.w("r")) for child in run)
            if complex_block:
                protected.append((start,start+len(content),part,i+1))
            start+=len(content)+1
    return protected


def note_order(path,rows):
    """Map each end/footnote paragraph to the first inline call in body reading order."""
    import word_blocks as wb
    offsets={}
    pos=0
    for part,i,content in rows:
        offsets[part,i]=(pos,pos+len(content))
        pos+=len(content)+1
    ranges=[]
    calls={}
    with ZipFile(path) as z:
        body="word/document.xml"
        for i,p in enumerate(wb.paragraphs(wb.xml(z,body))):
            at=offsets[body,i][0]
            for node in p.iter():
                if next(node.iterancestors(wb.w("p")),None) is not p:
                    continue
                if node.tag==wb.w("t"):
                    at+=len(node.text or "")
                for typ in ("footnote","endnote"):
                    if node.tag==wb.w(typ+"Reference"):
                        calls.setdefault((typ,node.get(wb.w("id"))),(at,len(calls)))
        for typ in ("footnote","endnote"):
            part="word/"+typ+"s.xml"
            if part not in z.namelist():
                continue
            for i,p in enumerate(wb.paragraphs(wb.xml(z,part))):
                parent=next(p.iterancestors(wb.w(typ)),None)
                call=calls.get((typ,parent.get(wb.w("id")))) if parent is not None else None
                if call:
                    ranges.append((*offsets[part,i],*call))
    return ranges


def write_docx(source, destination, rows, patches):
    import word_blocks as wb
    spans=[]
    at=0
    for part,i,s in rows:
        spans.append((at,at+len(s),part,i,s))
        at+=len(s)+1
    with ZipFile(source) as z:
        trees = {}
        for patch in sorted(patches,key=lambda p:p["start"],reverse=True):
            start,end,new=patch["start"],patch["end"],patch["after"]
            touched=[row for row in spans if row[1]>=start and row[0]<end]
            if not touched:
                raise ValueError("Word anchor outside paragraph")
            left,right=touched[0],touched[-1]
            if left[2]!=right[2]:
                raise ValueError("Word patch crosses document parts")
            part=left[2]
            if part not in trees:
                tree=wb.xml(z,part)
                trees[part]=(tree,wb.paragraphs(tree))
            tree,blocks=trees[part]
            p=blocks[left[3]]
            if len(touched)==1 and "\n" not in new:
                current=wb.paragraph_text(p)
                old=patch["before"]
                offset=start-left[0]
                if current[offset:offset+len(old)]!=old:
                    raise ValueError("Word paragraph changed before write")
                occurrence=sum(1 for m in re.finditer(re.escape(old),current) if m.start()<=offset)
                wb.rewrite(p,dict(before=current,replacements=[dict(old=old,new=new,occurrence=occurrence)]))
                continue
            if not patch.get("bibliography") or start!=left[0] or end!=right[1]:
                raise ValueError("use full paragraphs for multi-line Word bibliography")
            old_blocks=[blocks[r[3]] for r in touched]
            parent=p.getparent()
            if any(n.getparent() is not parent for n in old_blocks) or list(parent)[parent.index(p):parent.index(p)+len(old_blocks)]!=old_blocks:
                raise ValueError("bibliography crosses table, section or other structural boundary")
            for n in old_blocks:
                if any(e.tag not in (wb.w("pPr"),wb.w("r")) for e in n) or any(
                    c.tag not in (wb.w("rPr"),wb.w("t")) for run in n.findall(wb.w("r")) for c in run) or list(n.iter(wb.w("sectPr"))):
                    raise ValueError("preserve complex bibliography fields or section break")
            idx=parent.index(p)
            for line in new.split("\n"):
                n=copy.deepcopy(p)
                for c in list(n):
                    if c.tag!=wb.w("pPr"):
                        n.remove(c)
                template=p.find(wb.w("r"))
                if template is None:
                    template=wb.ET.Element(wb.w("r"))
                n.extend(wb.make_run(template,*f) for f in wb.fragments(line))
                parent.insert(idx,n)
                idx+=1
            for n in old_blocks:
                parent.remove(n)
        with ZipFile(destination,"w") as out:
            for entry in z.infolist():
                data = wb.ET.tostring(trees[entry.filename][0],encoding="UTF-8",xml_declaration=True) if entry.filename in trees else z.read(entry.filename)
                out.writestr(entry,data)


def render_word(path):
    exe=shutil.which("soffice") or shutil.which("libreoffice")
    pdf=path.with_suffix(".pdf")
    if exe:
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([exe,"-env:UserInstallation="+Path(temp).resolve().as_uri(),"--headless",
                            "--convert-to","pdf","--outdir",str(path.parent),str(path)], check=True,
                           capture_output=True,timeout=55)
    elif sys.platform=="win32":
        script=('import sys,win32com.client as c; w=c.DispatchEx("Word.Application"); w.Visible=False; w.DisplayAlerts=0\n'
                'try:\n w.AutomationSecurity=3\n d=w.Documents.Open(sys.argv[1],ReadOnly=True,AddToRecentFiles=False)\n'
                ' try: d.ExportAsFixedFormat(sys.argv[2],17)\n finally: d.Close(False)\nfinally: w.Quit()')
        subprocess.run([sys.executable,"-c",script,str(path.resolve()),str(pdf.resolve())],
                       check=True,capture_output=True,timeout=55)
    if not pdf.is_file() or not pdf.read_bytes().startswith(b"%PDF-"):
        raise ValueError("native Office PDF renderer unavailable")
    return pdf.name


def rendered_field_errors(pdf):
    exe=shutil.which("pdftotext")
    if not exe:
        return []
    plain=subprocess.run([exe,"-layout","-enc","UTF-8",str(pdf),"-"],
                         check=True,capture_output=True,timeout=20).stdout.decode("utf-8")
    errors=[]
    for page,content in enumerate(plain.split("\f"),1):
        for m in re.finditer(r"(?:Error!\s*(?:Reference source not found|Bookmark not defined)|错误[!！]\s*未找到引用源|错误[!！]\s*未定义书签)",content,re.I):
            errors.append(dict(type="broken-rendered-field",page=page,excerpt=m[0],artifact=pdf.name))
    return errors


def rid(scope,key):
    # Reversible encoding avoids collisions between punctuation and Unicode keys.
    return "cs-"+scope.encode().hex()+"-"+key.encode().hex()


def fmt_xml(s):
    return re.sub(r"\*([^*\n]+)\*", r"<italic>\1</italic>", html.escape(s))


def native_marker(kind,scope,group,mark,entries,biblatex):
    keys=list(dict.fromkeys(l["canonical"] for l in group))
    ids=[rid(scope,k) for k in keys]
    if kind=="jats":
        return '<xref ref-type="bibr" rid="'+" ".join(ids)+'">'+fmt_xml(mark).replace("&lt;sup&gt;","<sup>").replace("&lt;/sup&gt;","</sup>")+"</xref>"
    if kind=="tex":
        if any(l.get("locator") for l in group):
            return ", ".join("\\cite["+tex_plain(l["locator"])+"]{"+rid(scope,l["canonical"])+"}" if l.get("locator")
                             else "\\cite{"+rid(scope,l["canonical"])+"}" for l in group)
        return "\\cite{"+",".join(ids)+"}"
    return mark


def tex_plain(s):
    chars={"\\":r"\textbackslash{}", "{":r"\{", "}":r"\}", "%":r"\%", "&":r"\&",
           "#":r"\#", "_":r"\_", "$":r"\$", "~":r"\textasciitilde{}", "^":r"\textasciicircum{}"}
    return "".join(chars.get(c,c) for c in str(s))


def bibliography(kind, scope, entries, heading, biblatex):
    if kind=="jats":
        title="<title>"+html.escape(heading)+"</title>" if heading else ""
        return "<ref-list>"+title+"".join('<ref id="'+rid(scope,k)+'"><mixed-citation>'+fmt_xml(v)+"</mixed-citation></ref>" for k,v in entries)+"</ref-list>"
    if kind=="tex":
        if biblatex:
            return r"\printbibliography"
        return "\\begin{thebibliography}{"+str(max(1,len(entries)))+"}\n"+"\n".join(
            "\\bibitem{"+rid(scope,k)+"} "+tex_plain(re.sub(r"^\[\d+\]\s*","",v)) for k,v in entries)+"\n\\end{thebibliography}"
    return "\n\n".join(([heading] if heading else [])+[v for k,v in entries])


def write_biblatex(items, scopes, path):
    lines=[]
    for scope,entries in scopes.items():
        for k,_ in entries:
            row=items[k]
            typ={"article-journal":"article","book":"book","chapter":"incollection","paper-conference":"inproceedings",
                 "thesis":"thesis","report":"report"}.get(row.get("type"),"misc")
            fields = {target:tex_plain(row[src]) for src,target in (("title","title"),("container-title","journaltitle"),
                      ("DOI","doi"),("volume","volume"),("issue","number"),("page","pages"),("URL","url"),("publisher","publisher")) if row.get(src)}
            if row.get("type")=="article-journal" and row.get("number"):
                fields["eid"]=tex_plain(row["number"])
            if year(row):
                fields["year"]=year(row)
            if row.get("author"):
                fields["author"]=" and ".join(("{"+tex_plain(a["literal"])+"}") if "literal" in a else
                                              tex_plain(", ".join(filter(None,[a.get("family"),a.get("given")]))) for a in row["author"])
            lines.append("@"+typ+"{"+rid(scope,k)+",\n"+",\n".join("  "+f+" = {"+v+"}" for f,v in fields.items())+"\n}")
    path.write_text("\n\n".join(lines),encoding="utf-8")


def native_problems(kind,text,bibkeys):
    issues=[]
    if kind=="jats":
        root=ElementTree.fromstring(text)
        nodes=list(root.iter())
        refs=[e.get("id") for e in nodes if e.tag.split("}")[-1]=="ref" and e.get("id")]
        cites=[k for e in nodes if e.tag.split("}")[-1]=="xref" and e.get("ref-type")=="bibr" for k in e.get("rid","").split()]
    elif kind=="tex":
        text=re.sub(r"(?<!\\)%[^\n]*","",text)
        cites=[k.strip() for c in re.findall(r"\\(?:[A-Za-z]*cite[A-Za-z]*|nocite)\*?(?:\s*\[[^\]]*\])*\s*\{([^{}]+)\}",text) for k in c.split(",")]
        refs=re.findall(r"\\bibitem(?:\[[^]]*\])?\{([^}]+)\}",text)+list(bibkeys)
    else:
        return []
    if set(refs)!=set(cites) or len(refs)!=len(set(refs)):
        issues.append(dict(type="native-cross-reference",dangling=sorted(set(cites)-set(refs)),
                           unused=sorted(set(refs)-set(cites)),duplicate_targets=len(refs)-len(set(refs))))
    return issues

