"""Create page/box-addressed evidence cards and inspectable table cells from local sources."""
import re
import hashlib
import shutil
import subprocess
from pathlib import Path
from xml.etree import ElementTree
from evidence import digest, read, save

CAPTION = re.compile(r"^\s*(?:table|figure|fig\.|tab\.|图|表)\s*(?:[0-9一二三四五六七八九十]+|[IVXLCDM]+\b)",re.I)
NUMBER = re.compile(r"^[−–+<>=~±-]?\d+(?:[.,]\d+)?(?:[%*†‡])?$")


def rect(words):
    return [min(w[0] for w in words),min(w[1] for w in words),max(w[2] for w in words),max(w[3] for w in words)]


def numeric_grid(words):
    """Recognize aligned word columns in one PDF block. Ambiguous layouts stay text."""
    lines=[]
    for w in sorted(words,key=lambda w:((w[1]+w[3])/2,w[0])):
        y=(w[1]+w[3])/2
        if not lines or abs(y-lines[-1][0])>max(2,(w[3]-w[1])*.33):
            lines.append((y,[]))
        lines[-1][1].append(w)
    rows=[sorted(row,key=lambda w:w[0]) for _,row in lines]
    if len(rows)<3 or len(rows)>90:
        return
    for h,r in enumerate(rows[:-2]):
        for first in range(len(r)):
            centers=[(w[0]+w[2])/2 for w in r[first:]]
            if not 2<=len(centers)<=30 or any(b-a<6 for a,b in zip(centers,centers[1:])):
                continue
            cells=[[r[:first]]+[[w] for w in r[first:]]]
            for after in rows[h+1:]:
                if len(after)<=len(centers):
                    break
                values=after[-len(centers):]
                if NUMBER.fullmatch(after[-len(centers)-1][4]):
                    break
                if sum(bool(NUMBER.match(w[4])) for w in values)<max(1,len(values)*.6):
                    break
                if any(abs((w[0]+w[2])/2-x)>max(6,min(b-a for a,b in zip(centers,centers[1:]))*.38) for x,w in zip(centers,values)):
                    break
                cells.append([after[:-len(centers)]]+[[w] for w in values])
            if len(cells)<3:
                continue
            matrix=[[" ".join(w[4] for w in cell) for cell in row] for row in cells]
            if len(set(matrix[0]))!=len(matrix[0]) or len({r[0] for r in matrix[1:]})!=len(matrix)-1:
                continue
            return matrix,[dict(rect=rect(cell) if cell else None,words=[dict(text=w[4],box=list(w[:4])) for w in cell]) for row in cells for cell in row]


def split_blocks(value, limit=700):
    value=value.strip()
    while len(value)>limit:
        stop=max(value.rfind(c,limit//2,limit) for c in (". ","。","\n","; "," "))
        end=stop+1 if stop>=0 else limit
        yield value[:end].strip()
        value=value[end:].lstrip()
    if value:
        yield value


def extract(base,source,work):
    path=(base/source).resolve()
    fingerprint=digest(path)
    tag=fingerprint[:16]
    folder=work/"evidence"/tag
    folder.mkdir(parents=True,exist_ok=True)
    suffix=path.suffix.lower()
    blocks=[]
    tables=[]
    warnings=[]
    def block(page,txt,box=None,kind="text"):
        for para in split_blocks(txt):
            if para:
                blocks.append(dict(page=page,quote=para,box=box,kind=kind))
    if suffix==".pdf":
        try:
            import fitz
        except ImportError:
            exe=shutil.which("pdftotext")
            if not exe:
                raise ValueError("PDF reader unavailable")
            res=subprocess.run([exe,"-layout","-enc","UTF-8",str(path),"-"],capture_output=True,check=True,timeout=60)
            for i,page in enumerate(res.stdout.decode("utf8").split("\f"),1):
                for para in re.split(r"\n\s*\n",page):
                    block(i,para)
        else:
            with fitz.open(path) as doc:
                for num,page in enumerate(doc,1):
                    raw=[b for b in page.get_text("blocks") if b[6]==0 and b[4].strip()]
                    if not raw:
                        warnings.append(f"p.{num} contains no text layer; inspect page image or OCR")
                        continue
                    captions=[b for b in raw if CAPTION.match(b[4])]
                    words_by_block={}
                    if captions:
                        for w in page.get_text("words"):
                            words_by_block.setdefault(w[5],[]).append(w)
                    for b in raw:
                        block(num,b[4],list(b[:4]),"caption" if CAPTION.match(b[4]) else "text")
                        words=words_by_block.get(b[5],[])
                        if len(words)<8 or sum(bool(NUMBER.match(w[4])) for w in words)<5:
                            continue
                        grid=numeric_grid(words)
                        if not grid:
                            continue
                        compatible=[c for c in captions if re.match(r"^\s*(table|tab\.|表)",c[4],re.I)
                                    and min(b[2],c[2])-max(b[0],c[0])>.45*min(b[2]-b[0],c[2]-c[0])]
                        if not compatible:
                            continue
                        caption=min(compatible,key=lambda c:min(abs(c[3]-b[1]),abs(c[1]-b[3])))
                        if min(abs(caption[3]-b[1]),abs(caption[1]-b[3]))>100:
                            continue
                        matrix,cells=grid
                        stem=f"p{num}-b{b[5]}"
                        transcript=folder/(stem+".txt")
                        geometry=folder/(stem+".json")
                        table_text="\n".join(" | ".join(row) for row in matrix)
                        save(transcript,table_text+"\n")
                        save(geometry,dict(sha256=fingerprint,page=num,source=source,matrix=matrix,cells=cells,caption=caption[4].strip(),caption_box=list(caption[:4]),
                                           transcript_sha256=digest(transcript),points=list(b[:4])))
                        tables.append(dict(page=num,kind="table",quote=table_text,caption=caption[4].strip(),
                                           box=list(b[:4]),file=str(transcript),geometry=str(geometry),start=0))
    elif suffix in (".csv",".tsv",".json"):
        from structured import cards as source_rows
        blocks.extend(source_rows(path))
    elif suffix in (".xml",".nxml"):
        tree=ElementTree.parse(path)
        for node in tree.iter():
            typ=node.tag.rsplit("}",1)[-1]
            if typ in ("p","article-title","head","row","tr") and not any(c.tag.rsplit("}",1)[-1] in ("p","tr","row") for c in node):
                block(None," ".join(" ".join(node.itertext()).split()),kind="text")
    elif suffix==".docx":
        from native import projection
        _,rows=projection(path)
        for part,index,value in rows:
            first=len(blocks)
            block(None,value,kind="text")
            for paragraph in blocks[first:]:
                paragraph["location"]=f"{part}, paragraph {index+1}"
    else:
        for i,page in enumerate(read(path).split("\f"),1):
            for para in re.split(r"(?:\r?\n){2,}",page):
                block(i,para)
    head="\n".join(b["quote"] for b in blocks[:15])[:4000]
    transcript=folder/"passages.txt"
    chunks=[]
    pos=0
    for b in blocks:
        chunks.append(b["quote"]+"\n\n")
        b.update(start=pos,file=str(transcript))
        pos+=len(chunks[-1])
    save(transcript,"".join(chunks))
    cards=blocks+tables
    for i,b in enumerate(cards,1):
        b.update(id=tag+"-"+str(i),original=source,original_sha256=fingerprint)
    return dict(original=source,sha256=fingerprint,head=head,warnings=warnings,cards=cards)


def visual_excerpt(base,source,page_number,coords,transcription,work):
    """Attach an explicitly reviewed transcription to the original PDF crop, including image-only pages."""
    import fitz
    path=base/source
    sha=digest(path)
    if not transcription.strip() or len(coords)!=4:
        raise ValueError("provide the verbatim visual transcription and four PDF point coordinates")
    with fitz.open(path) as pdf:
        if not 1<=page_number<=len(pdf):
            raise ValueError("page outside PDF")
        page=pdf[page_number-1]
        clip=fitz.Rect(coords)
        if clip.is_empty or clip.is_infinite or not page.rect.contains(clip):
            raise ValueError("crop must be within the original page")
        pixels=page.get_pixmap(matrix=fitz.Matrix(2,2),clip=clip,alpha=False)
        image=pixels.tobytes("png")
    token=hashlib.sha256(image+transcription.encode("utf8")).hexdigest()[:16]
    folder=work/"evidence"/sha[:16]
    path=folder/(token+".txt")
    image_path=folder/(token+".png")
    save(path,transcription+"\n")
    image_path.write_bytes(image)
    return dict(id=sha[:16]+"-visual-"+token,kind="reviewed-transcription",page=page_number,box=list(clip),
                original=source,original_sha256=sha,quote=transcription,start=0,file=str(path),
                page_image=str(image_path),page_image_sha256=digest(image_path))

