"""Extract a selected PDF table by page coordinates and preserve a view of the original."""
import argparse
from pathlib import Path
from evidence import save, digest


def extract(pdf,page_number,xs,ys,out):
    import fitz
    if min(len(xs),len(ys))<3 or sorted(set(xs))!=xs or sorted(set(ys))!=ys:
        raise ValueError("provide increasing cell boundaries including the header and row-label column")
    with fitz.open(pdf) as doc:
        if not 1<=page_number<=len(doc):
            raise ValueError("page number outside PDF")
        page=doc[page_number-1]
        area=fitz.Rect(xs[0],ys[0],xs[-1],ys[-1])
        if not page.rect.contains(area):
            raise ValueError("table rectangle outside page")
        words=page.get_text("words",sort=True)
        cells=[]
        matrix=[]
        for y0,y1 in zip(ys,ys[1:]):
            row=[]
            for x0,x1 in zip(xs,xs[1:]):
                cell=fitz.Rect(x0,y0,x1,y1)
                found=[w for w in words if x0<=(w[0]+w[2])/2<x1 and y0<=(w[1]+w[3])/2<y1]
                value=" ".join(w[4] for w in found)
                if "|" in value or "\n" in value:
                    raise ValueError("cell contains output delimiter; inspect original table")
                row.append(value)
                cells.append(dict(rect=list(cell),text=value,words=[dict(text=w[4],box=list(w[:4])) for w in found]))
            matrix.append(row)
        if not all(matrix[0][1:]) or not all(r[0] for r in matrix[1:]):
            raise ValueError("blank column/row labels; revise bounds or manually inspect merged headers")
        out.mkdir(parents=True,exist_ok=True)
        save(out/"table.txt","\n".join(" | ".join(r) for r in matrix)+"\n")
        save(out/"cells.json",dict(source=pdf.name,sha256=digest(pdf),page=page_number,points=list(area),matrix=matrix,
                                   transcript_sha256=digest(out/"table.txt"),cells=cells))
        page.get_pixmap(matrix=fitz.Matrix(2,2),clip=area,alpha=False).save(out/"table.png")
    return out/"table.txt"


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("pdf",type=Path)
    p.add_argument("--page",required=True,type=int)
    p.add_argument("--x",required=True,help="comma-separated PDF point boundaries, left to right")
    p.add_argument("--y",required=True,help="comma-separated PDF point boundaries, top to bottom")
    p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    print(extract(a.pdf,a.page,[float(v) for v in a.x.split(",")],[float(v) for v in a.y.split(",")],a.out))

