"""Generate a small synthetic paper and two-page continuation table for local use."""
import json
from pathlib import Path
import sys
import pymupdf as pdf


def grid(page, x, y, rows, widths):
    col_x=[x]
    for width in widths:
        col_x.append(col_x[-1]+width)
    for i in range(len(rows)+1):
        page.draw_line((x,y+i*24),(col_x[-1],y+i*24))
    for cx in col_x:
        page.draw_line((cx,y),(cx,y+len(rows)*24))
    for i,row in enumerate(rows):
        for j,text in enumerate(row):
            page.insert_text((col_x[j]+5,y+17+i*24),text,fontsize=11)


def build(root):
    root.mkdir(parents=True,exist_ok=True)
    doc=pdf.open()
    for i,(name,value) in enumerate([("Control","2.50"),("Repeat","3.75")]):
        page=doc.new_page(width=500,height=650)
        page.insert_text((30,28),"Calibration notebook",fontsize=9)
        if i:
            page.insert_text((42,64),"tion before shutdown.",fontsize=11)
        page.insert_text((42,90),"1. Measurement" if not i else "2. Replication",fontsize=16)
        page.insert_text((42,145),"Table 1. Calibration" + (" (continued)" if i else ""),fontsize=11)
        rows = [[name,value],["Check","4.50"]] if i else [["Sample","Signal (mV)"],[name,value]]
        grid(page,42,158,rows,[180,145])
        page.insert_text((42,300),"y = x",fontsize=14)
        x_end = 42+pdf.get_text_length("y = x",fontname="helv",fontsize=14)
        page.insert_text((x_end,296),"2",fontsize=9)
        page.insert_text((330,300),"(1)",fontsize=14)
        if not i:
            page.insert_text((42,580),"Inspect the calibra-",fontsize=11)
    doc.save(root/"sample.pdf")
    doc.close()
    (root/"task.md").write_text("Report the signal of the Repeat sample from the continued table, with unit and cell evidence.",encoding="utf-8")
    schema={"type":"object","additionalProperties":False,
            "properties":{"case_id":{"type":"string"},"measurement":{"type":"object",
            "properties":{"sample":{"type":"string"},"value":{"type":"number"},"unit":{"type":"string"}},
            "required":["sample","value","unit"]}},"required":["case_id","measurement"]}
    (root/"case.json").write_text(json.dumps({"case_id":"synthetic-calibration","output_contract":schema}),encoding="utf-8")


if __name__=="__main__":
    build(Path(sys.argv[1]))
