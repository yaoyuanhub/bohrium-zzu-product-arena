"""Run Tesseract without mixing recognition results with native PDF text."""
import argparse
import csv
from hashlib import sha256
from io import StringIO
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

VIEW = "tesseract-words-v1"
RISK = re.compile(r"[\d−±]|(?<!\w)[OIl](?!\w)")


def parse_pages(value):
    selected = set()
    if value:
        for group in value.split(","):
            ends = [int(n) for n in group.split("-")]
            if len(ends) not in (1, 2) or not 1 <= ends[0] <= ends[-1] or ends[-1] - ends[0] > 10000:
                raise ValueError("Invalid OCR page selection; use 1,3-6")
            selected.update(range(ends[0], ends[-1]+1))
    return sorted(selected)


def options(args):
    result = {"enabled": not getattr(args, "no_ocr", False),
            "language": getattr(args, "ocr_lang", "eng"),
            "dpi": getattr(args, "ocr_dpi", 240),
            "pages": parse_pages(getattr(args, "ocr_pages", "")),
            "seconds": getattr(args, "ocr_seconds", 90)}
    regions = {}
    for spec in getattr(args,"ocr_region",[]) or []:
        page, _, coords = spec.partition(":")
        bounds = [float(x) for x in coords.split(",")] if coords else []
        if not (page.isdecimal() and int(page)>0 and len(bounds)==4 and
                0<=bounds[0]<bounds[2]<=1 and 0<=bounds[1]<bounds[3]<=1):
            raise ValueError("Use --ocr-region PAGE:left,top,right,bottom with normalized bounds")
        if page in regions:
            raise ValueError("Only one explicit OCR region per page can be indexed at a time")
        regions[str(int(page))] = bounds
    if regions:
        result["regions"] = regions
    return result


def validate(settings):
    if (not re.fullmatch(r"[A-Za-z0-9_+]+", settings["language"]) or
            not 100 <= settings["dpi"] <= 600 or not 1 <= settings["seconds"] <= 900):
        raise ValueError("Use a Tesseract language, DPI 100–600 and a positive limit up to 900 seconds")


def words_from_tsv(raw):
    for row in csv.DictReader(StringIO(raw), delimiter="\t", quoting=csv.QUOTE_NONE):
        if row.get("level") != "5" or not row.get("text", "").strip():
            continue
        area = tuple(int(row[key]) for key in ("left", "top", "width", "height"))
        x, y, w, h = area
        yield {"text": row["text"], "pixels": [x,y,x+w,y+h], "confidence": round(float(row["conf"]),2),
               "line": [int(row[k]) for k in ("block_num", "par_num", "line_num")]}


def library_ocr(image, lang, psm):
    from PIL import Image
    import tesserocr

    path = os.environ.get("NANOPUB_TESSDATA") or os.environ.get("TESSDATA_PREFIX")
    before = Path.cwd()
    with Image.open(image) as pixels:
        pixels.load()
        # The native Windows library uses narrow paths for traineddata.
        if path:
            os.chdir(path)
        try:
            config = {"path":"."} if path else {}
            with tesserocr.PyTessBaseAPI(lang=lang, psm=psm, **config) as api:
                api.SetImage(pixels)
                api.Recognize()
                iterator = api.GetIterator()
                words = []
                if iterator is not None:
                    line = 0
                    while True:
                        if iterator.IsAtBeginningOf(tesserocr.RIL.TEXTLINE):
                            line += 1
                        word = iterator.GetUTF8Text(tesserocr.RIL.WORD)
                        box = iterator.BoundingBox(tesserocr.RIL.WORD)
                        if word and word.strip() and box:
                            words.append({"text":word.strip(), "pixels":list(box),
                                          "confidence":round(iterator.Confidence(tesserocr.RIL.WORD),2),
                                          "line":[line]})
                        if not iterator.Next(tesserocr.RIL.WORD):
                            break
                return {"words": words, "backend": "tesserocr", "version": api.Version(),
                        "binding_version": getattr(tesserocr, "__version__", "unknown")}
        finally:
            os.chdir(before)


def recognize(path, lang, timeout, psm):
    executable = shutil.which("tesseract")
    if executable:
        version = subprocess.run([executable, "--version"], capture_output=True, timeout=min(5,timeout))
        version_text = (version.stdout or version.stderr).decode("utf-8", errors="replace").splitlines()
        proc = subprocess.run([executable, str(path), "stdout", "-l", lang, "--psm", str(psm), "tsv"],
                              timeout=timeout, capture_output=True)
        if proc.returncode:
            raise ValueError(proc.stderr.decode("utf-8", errors="replace")[:500])
        return {"words":list(words_from_tsv(proc.stdout.decode("utf-8", errors="replace"))),
                "backend":"tesseract-tsv", "version":version_text[0] if version_text else "unknown"}
    proc = subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), str(path), lang, str(psm)],
                          timeout=timeout, capture_output=True, encoding="utf-8")
    if proc.returncode:
        raise ValueError(proc.stderr.strip()[-600:])
    return json.loads(proc.stdout)


def map_pixels(box, width, height, region):
    left,top,right,bottom = region
    return [round(left+box[0]/width*(right-left),6),round(top+box[1]/height*(bottom-top),6),
            round(left+box[2]/width*(right-left),6),round(top+box[3]/height*(bottom-top),6)]


def scan_page(page, settings, limit, region=None, directory=None, stem=None):
    """Render native PDF pixels and retain original OCR words with normalized positions."""
    import fitz

    roi = region or [0,0,1,1]
    rectangle = page.rect
    clip = fitz.Rect(roi[0]*rectangle.width,roi[1]*rectangle.height,
                     roi[2]*rectangle.width,roi[3]*rectangle.height)
    pix = page.get_pixmap(clip=clip,dpi=settings["dpi"],colorspace=fitz.csGRAY,alpha=False)
    rendered = pix.tobytes("png")
    phase = 6 if region else 3
    with tempfile.TemporaryDirectory() as temporary:
        if directory:
            directory = Path(directory)
            directory.mkdir(parents=True, exist_ok=True)
        path = (directory or Path(temporary)) / ((stem or "page") + ".png")
        path.write_bytes(rendered)
        result = recognize(path.resolve(), settings["language"], max(1,limit), phase)
    packed = {}
    for word in result["words"]:
        word["bbox"] = map_pixels(word.pop("pixels"), pix.width, pix.height, roi)
        word["risk"] = bool(RISK.search(word["text"])) and (
            word["confidence"] < 85 or bool(re.search(r"[-−±.OIl]", word["text"])))
        packed.setdefault(tuple(word["line"]), []).append(word)
    lines = []
    for words in packed.values():
        xb,yb,xe,ye = zip(*(word["bbox"] for word in words))
        lines.append({"bbox":[min(xb),min(yb),max(xe),max(ye)],
                      "text":" ".join(word["text"] for word in words),"words":words})
    info = {key:value for key,value in result.items() if key != "words"}
    info.update(view=VIEW, page=page.number+1, language=settings["language"], dpi=settings["dpi"],
                region=roi, print_rotation=page.rotation, preprocess="grayscale rendering; no character rewriting",
                psm=phase, image_sha256=sha256(rendered).hexdigest(), lines=lines)
    info["status"] = "transcribed" if lines else "empty_recognition"
    return info


def main():
    args = argparse.ArgumentParser()
    args.add_argument("image", type=Path)
    args.add_argument("language")
    args.add_argument("psm", type=int)
    opts = args.parse_args()
    try:
        record = library_ocr(opts.image, opts.language, opts.psm)
        sys.stdout.buffer.write(json.dumps(record, ensure_ascii=False).encode("utf-8"))
    except (ImportError, OSError, RuntimeError, TypeError) as exc:
        sys.stderr.buffer.write(f"Tesseract library unavailable or language data missing: {exc}".encode("utf-8"))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
