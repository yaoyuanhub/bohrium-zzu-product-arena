"""Locate section/figure candidates or read a rectangular region of an actual PDF."""
import argparse
import json
import re
from pathlib import Path


def section_label(text):
    label = re.fullmatch(r"(\d+(?:\.\d+){0,3})[.)]?\s+([^\n]{2,88})", text)
    if label and re.search(r"[A-Za-z\u4e00-\u9fff]", label[2]) and not label[2].endswith((".", ";", ",")):
        return label[1] + " " + label[2]
    return None


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf", type=Path)
    p.add_argument("--page", type=int, help="one-based physical page")
    p.add_argument("--box", type=float, nargs=4, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
    p.add_argument("--png", type=Path, help="render page or box for visual inspection")
    a = p.parse_args()
    try:
        import fitz
    except ImportError:
        p.exit(2, "PyMuPDF unavailable; use runtime PDF render tools and source_index instead.\n")
    if (a.box or a.png) and a.page is None:
        p.error("--box/--png require --page")
    with fitz.open(a.pdf) as pdf:
        if pdf.needs_pass:
            p.exit(2, "encrypted: need an authorized readable copy\n")
        if a.page is None:
            print(json.dumps({"file": a.pdf.name, "pages": len(pdf), "bookmarks": pdf.get_toc()},
                             ensure_ascii=False))
            for i,page in enumerate(pdf):
                for block in page.get_text("blocks"):
                    if block[6] != 0:
                        continue
                    txt = block[4].strip()
                    label = section_label(txt)
                    if label is None and re.match(r"^(?:Table|Figure|Fig\.|表|图)\s*[\dA-Z]+[.:：\s]", txt):
                        label = " ".join(txt.split())[:135]
                    if label:
                        print(json.dumps({"page": i+1, "candidate": label,
                                          "box": [round(n,1) for n in block[:4]]}, ensure_ascii=False))
            return
        if not 1 <= a.page <= len(pdf):
            p.error("--page outside the document")
        pg = pdf[a.page - 1]
        clip = pg.rect & fitz.Rect(a.box) if a.box else pg.rect
        if clip.is_empty:
            p.error("empty page region")
        print(json.dumps({"file": a.pdf.name, "physical_page": a.page, "box": list(clip)}))
        if a.png:
            a.png.parent.mkdir(parents=True, exist_ok=True)
            pg.get_pixmap(matrix=fitz.Matrix(2,2), clip=clip, alpha=False).save(str(a.png))
        print(pg.get_text("text", clip=clip, sort=True))


if __name__ == "__main__":
    main()
