# 示例：交回一篇含分组测量表的可编辑短稿

本目录是自拟接口示例。case.json 给定交付合同，source/ 给原始读数，project/ 是示范可编辑工程。result.illustrative.json 是明确标记的示意输出。数字与虚拟文献仅用于说明调用。需要 Python 3.8+、pdflatex、bibtex、article、amsmath、plain.bst。完整 JSON Schema 检查需要 jsonschema，PDF 开页检查可用 pdfinfo 或环境内 PDF 阅读工具。

以下为 POSIX shell 示例，从 example 目录开始。OUT 与 WORK 指向这一次运行的两个新目录，避免复用旧 PDF 或把日志打入源稿。

    S="$(cd .. && pwd)"
    WORK="$(mktemp -d)"
    OUT="$(mktemp -d)"
    cp -R project "$OUT/manuscript"
    python3 "$S/scripts/manuscript.py" discover source --draft "$OUT/manuscript" --query "Cooling reference and test" --report "$WORK/passages.json"
    python3 "$S/scripts/manuscript.py" verify decisions.json source "$OUT/manuscript" --report "$WORK/decisions.json"
    python3 "$S/scripts/build.py" inspect "$OUT/manuscript"
    python3 "$S/scripts/build.py" build "$OUT/manuscript" --main main.tex --engine pdflatex --bindings bindings.json --record "$WORK/final"
    python3 "$S/scripts/check_facts.py" checks-grid.json source "$OUT/manuscript" "$WORK/grid.json"
    python3 "$S/scripts/check_facts.py" checks-derived.json source "$OUT/manuscript" "$WORK/delta.json"
    python3 "$S/scripts/check_facts.py" checks.json source "$OUT/manuscript" "$WORK/readings.json"
    cp "$WORK/final/project/main.pdf" "$OUT/manuscript.pdf"

打开并检查 PDF 的两个表、公式及文献。核对 build.json、三份数值记录和成品后再根据真实结果填写 result.next.json。若本例所有必查项通过，可从随附的示意文件起步：

    cp result.illustrative.json "$OUT/result.next.json"
    python3 "$S/scripts/check_result.py" case.json "$OUT/result.next.json" --path-field /main --path-field /pdf --final-pdf manuscript.pdf --project manuscript --build-record "$WORK/final/build.json" --facts-report "$WORK/grid.json" --facts-report "$WORK/delta.json" --facts-report "$WORK/readings.json" --decision-report "$WORK/decisions.json" --sources source --report "$WORK/contract.json" --publish-as result.json

示意输出：最终 case_id 为 illustration-calibration，main 指向 manuscript/main.tex，pdf 指向 manuscript.pdf；构建报告显示实际工具、轮次、页码/标签和源稿指纹。checks-grid 的三个检查应得到 match，包括降温组 (12.50−10.00)/10.00 = 25.0%。纯字面值与差值核验分别读取另外两份报告。没有 jsonschema 或 pdfinfo 时交付检查提示需人工核验的部分。正式运行按各案合同写真实状态和证据。

可复查的故障：在另一份副本仅交换两张表的 `\label`，保留两处原 `\ref` 和来源，用 --baseline 指回原构建，再传 --bindings。此时 PDF 可能照常生成，绑定报告应列出错指的调用句。只对调表中两组数据而保留列名，checks-grid 应指出不相等的行键与完整列头。
