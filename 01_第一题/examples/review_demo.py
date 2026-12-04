"""Prepare review.json ONLY for the generated example, from its extracted cells."""
import json
from pathlib import Path
import re
import sys

out=Path(sys.argv[1])
dest=Path(sys.argv[2])
index=json.loads((out/"evidence/index.json").read_text("utf-8"))
if index["case_id"]!="synthetic-calibration":
    raise SystemExit("This example only supports the synthetic calibration case.")
for doc in index["documents"]:
    pages=[json.loads((out/item["file"]).read_text("utf-8")) for item in doc["pages"]]
    lookup={cell["id"]:cell for page in pages for table in page["tables"] for cell in table["cells"]}
    for page in pages:
        for table in page["tables"]:
            for value in table["cells"]:
                label=lookup.get(value.get("row_label"),{})
                if label.get("text")!="Repeat" or not value["column_headers"]:
                    continue
                head=lookup[value["column_headers"][-1]]
                unit=re.fullmatch(r"Signal \(([^)]+)\)",head["text"])
                if not unit:
                    continue
                result={"case_id":index["case_id"],"measurement":{"sample":label["text"],
                        "value":float(value["text"]),"unit":unit[1]}}
                review={"run_id":index["run_id"],"result":result,"status":"success",
                        "citations":{"/measurement/sample":[label["id"]],"/measurement/value":[value["id"]],
                                     "/measurement/unit":[head["id"]]},"uncertainty":[],
                        "measurement_checks":[{"cell_id":value["id"],"value_field":"/measurement/value",
                                               "unit_field":"/measurement/unit"}],
                        "quotes":[{"field":"/measurement/value","id":value["id"],"file":doc["path"],
                                   "physical_page":page["page"],"text":value["text"]}],
                        "changes":["Read row label, numeric cell and unit from the generated table."]}
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_text(json.dumps(review,indent=2,ensure_ascii=False),encoding="utf-8")
                print(dest)
                sys.exit(0)
raise SystemExit("The requested example row and header were not found.")
