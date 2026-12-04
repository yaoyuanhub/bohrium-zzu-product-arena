"""Optional OCR command and renderer. TSV geometry is retained as measured."""
from collections import defaultdict
import csv
import hashlib
from io import StringIO
import math
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import zlib
from tempfile import TemporaryDirectory
import time

from structure import union

DPI = 220
PIXEL_LIMIT = 12_000_000
LOW_CONFIDENCE = 75


def digest(path):
    with Path(path).open("rb") as stream:
        digest = hashlib.sha256()
        for block in iter(lambda: stream.read(1024*1024),b""):
            digest.update(block)
    return digest.hexdigest()


def remaining(deadline,limit):
    budget = min(limit,deadline-time.monotonic())
    if budget<=0:
        raise TimeoutError("case OCR budget exhausted")
    return budget


def command(args,deadline,limit=35,**kwargs):
    try:
        child = subprocess.run(args,capture_output=True,timeout=remaining(deadline,limit),**kwargs)
    except subprocess.TimeoutExpired as error:
        raise TimeoutError(f"{Path(args[0]).name} timed out") from error
    if child.returncode:
        detail = child.stderr.decode("utf-8","replace").strip()[-320:]
        raise RuntimeError(f"{Path(args[0]).name} failed ({child.returncode}): {detail}")
    return child


def available(directory,language):
    if not directory:
        return None
    return str(directory) if all((Path(directory)/(code+".traineddata")).is_file()
                                 for code in language.split("+")) else None


def discover(fitz,language,mode,requested):
    """Probe executables and language data once per invocation."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+(?:\+[A-Za-z0-9_-]+)*",language):
        raise ValueError("invalid OCR language code")
    plan = {"requested":requested,"mode":mode,"engines":{}}
    if mode=="off":
        return dict(plan,preferred=None,selection_reason="OCR disabled")
    deadline = time.monotonic()+10
    for backend in ("pymupdf","tesseract"):
        if requested not in ("auto",backend):
            continue
        config = {}
        if backend=="pymupdf":
            if not fitz:
                config["reason"]="PyMuPDF unavailable"
            else:
                config["version"]=getattr(fitz,"VersionBind",None)
                try:
                    config["language_data_dir"]=available(os.environ.get("TESSDATA_PREFIX") or fitz.get_tessdata(),language)
                except (RuntimeError,OSError,AttributeError):
                    pass
        else:
            exe=shutil.which("tesseract")
            if not exe:
                config["reason"]="Tesseract executable unavailable"
            else:
                config["executable"]=exe
                config["executable_sha256"]=digest(exe)
                try:
                    proc=command([exe,"--version"],deadline,4)
                    config["version"]=proc.stdout.decode("utf-8","replace").splitlines()[0]
                    directory=os.environ.get("TESSDATA_PREFIX")
                    if not directory:
                        info=command([exe,"--list-langs"],deadline,4)
                        match=re.search(r'"([^"]+)"',info.stdout.decode("utf-8","replace"))
                        directory=match[1] if match else None
                    config["language_data_dir"]=available(directory,language)
                except (RuntimeError,TimeoutError,OSError,IndexError) as error:
                    config["reason"]=str(error)
        directory=config.get("language_data_dir")
        if directory and "reason" not in config:
            config["language_data"]={code:digest(Path(directory)/(code+".traineddata"))
                                     for code in language.split("+")}
        elif "reason" not in config:
            config["reason"]=f"language_data_missing: {language}"
        plan["engines"][backend]=config
    preferred=next((k for k,v in plan["engines"].items() if not v.get("reason")),None)
    why = ("prefer installed PyMuPDF OCR; retain CLI for failures or Poppler pages" if preferred=="pymupdf" else
           "configured Tesseract CLI" if preferred=="tesseract" else
           "no requested OCR backend with the selected language data")
    return dict(plan,preferred=preferred,selection_reason=why)


def tesseract_lines(buffer,pixels,bounds,prefix,language,config,deadline):
    exe=config["executable"]
    with TemporaryDirectory(prefix="pdf-reader-ocr-") as folder:
        image=Path(folder)/"input.ppm"
        image.write_bytes(buffer)
        proc=command([exe,str(image),"stdout","--tessdata-dir",config["language_data_dir"],
                      "-l",language,"tsv"],deadline,35)
    return parse_tsv(proc.stdout.decode("utf-8-sig","replace"),pixels,bounds,prefix,language)


def parse_tsv(text,pixels,bounds,prefix,language):
    rows=csv.DictReader(StringIO(text),delimiter="\t")
    required={"level","block_num","par_num","line_num","left","top","width","height","conf","text"}
    if not required.issubset(rows.fieldnames or []):
        raise ValueError("Tesseract did not return a TSV word table")
    bands=defaultdict(list)
    pw,ph=pixels
    for row in rows:
        word=(row.get("text") or "").strip()
        if row["level"]!="5" or not word:
            continue
        try:
            x,y,w,h=(int(row[name]) for name in ("left","top","width","height"))
            confidence=float(row["conf"])
        except (ValueError,TypeError):
            continue
        if not 0<=confidence<=100 or w<=0 or h<=0:
            continue
        rect=[max(0,x),max(0,y),min(pw,x+w),min(ph,y+h)]
        if rect[2]<=rect[0] or rect[3]<=rect[1]:
            continue
        box=None
        if bounds:
            ox,oy,right,bottom=bounds
            sx,sy=(right-ox)/pw,(bottom-oy)/ph
            box=[ox+rect[0]*sx,oy+rect[1]*sy,ox+rect[2]*sx,oy+rect[3]*sy]
        key=tuple(row[k] for k in ("block_num","par_num","line_num"))
        bands[key].append({"text":word,"pixel_box":rect,"box":box,"confidence":confidence})
    lines=[]
    for (block,paragraph,_),words in bands.items():
        confidence=min(w["confidence"] for w in words)
        box=union([w["box"] for w in words]) if bounds else None
        line=dict(id=f"{prefix}-l{len(lines)+1}",text=" ".join(w["text"] for w in words),
                  box=box,source="ocr",ocr_backend="tesseract",direction=[1,0],bold=False,
                  language=language,confidence=confidence,review=confidence<LOW_CONFIDENCE,
                  block=f"{prefix}-{block}-{paragraph}",words=words,image_pixels=list(pixels))
        if box:
            line["size"]=(box[3]-box[1])*.8
        lines.append(line)
    counts=defaultdict(int)
    for line in lines:
        counts[line["block"]]+=1
        line["block_line"]=counts[line["block"]]
    return lines


def native_raster(page,box):
    from pages import fitz
    clip=fitz.Rect(box)&page.rect
    scale=min(DPI/72,math.sqrt(PIXEL_LIMIT/max(1,clip.get_area())))
    pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale),clip=clip,colorspace=fitz.csRGB,alpha=False)
    return pix,[pix.x/scale,pix.y/scale,(pix.x+pix.width)/scale,(pix.y+pix.height)/scale]


def poppler_raster(path,number,width,height,deadline):
    exe=shutil.which("pdftoppm")
    if not exe:
        raise FileNotFoundError("Poppler pdftoppm executable unavailable")
    # Cap pixels on large pages while keeping 220 DPI on normal paper.
    dpi=max(12,min(DPI,int(72*math.sqrt(PIXEL_LIMIT/max(1,width*height)))))
    with TemporaryDirectory(prefix="pdf-reader-poppler-") as folder:
        prefix=Path(folder)/"page"
        command([exe,"-cropbox","-f",str(number),"-l",str(number),"-r",str(dpi),
                 "-singlefile",str(path),str(prefix)],deadline,25)
        data=prefix.with_suffix(".ppm").read_bytes()
    match=re.match(rb"P6\s+(\d+)\s+(\d+)\s+255(?:\r\n|\s)",data)
    if not match:
        raise ValueError("Poppler did not produce an RGB PPM")
    pixels=(int(match[1]),int(match[2]))
    raster=data[match.end():]
    if len(raster)!=pixels[0]*pixels[1]*3:
        raise ValueError("Poppler PPM byte count disagrees with its dimensions")
    boundary=[0,0,width,height] if abs(pixels[0]-width*dpi/72)<=2 and abs(pixels[1]-height*dpi/72)<=2 else None
    return data,pixels,boundary,raster.count(255)!=len(raster)


def ppm_png(ppm,pixels):
    """Encode a known Poppler RGB raster for the evidence viewer."""
    width,height=pixels
    rgb=memoryview(ppm)[len(ppm)-width*height*3:]
    width_bytes=width*3
    scanlines=b"".join(b"\x00"+rgb[i:i+width_bytes].tobytes() for i in range(0,len(rgb),width_bytes))
    def chunk(kind,data):
        return struct.pack(">I",len(data))+kind+data+struct.pack(">I",zlib.crc32(kind+data))
    header=struct.pack(">IIBBBBB",width,height,8,2,0,0,0)
    return b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",header)+chunk(b"IDAT",zlib.compress(scanlines,6))+chunk(b"IEND",b"")
