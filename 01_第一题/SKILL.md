---
name: pdf-evidence-reader
description: 解析科研 PDF 的版面、正文、表格与公式，并按实际案例问题生成可以定位到原页的结构化结果。适用于多栏、跨页表、原生文字层及局部扫描混合的科研文档。
---

# 科研 PDF 证据解析

在评测环境，脚本位于 `/skills/weekly-skill/scripts/run.py`。使用 Python 3.9+。先读当次 `/input/case.json`、task.md、原 PDF 及可读的 environment/resources.yaml。核实材料路径、任务范围、要求的产物和每个 output_contract 字段的含义。若清单指定工具，先检查实际路径和帮助；按案例需要使用。题目标签不能替代材料。

## 取得原文与证据

```bash
python /skills/weekly-skill/scripts/run.py extract
```

- 默认从案例目录递归选 PDF。案例明确指定原件时传 `--pdf 相对路径`，可重复。指定物理页用 `--pages 2,4-6`。多文件页数不同时分别运行到不同工作输出，再按同一 case 整合来源。传 `--task PATH` 指向实际说明。工具读取原件、生成每页证据和可恢复的工作缓存。
- 打开 `/app/output/evidence/index.json`，按 documents 找到源文件、页数、问题、reading.md 和逐页 JSON。逐页 JSON 有源行 ID、原串、点坐标、字号/基线、原生顺序、重排方法、表格单元格与图片区域。优先搜索目标术语、表号、单位及前后原行；长文按页、按需读取。reading.md 分类标注重复页眉页脚，原始行保留。
- 遇无文字层或局部图像，选择实际可用的 OCR 语言，例如 `--language chi_sim+eng`。脚本使用已存在的 PyMuPDF/Tesseract 语言数据。若缺少引擎/语言包，利用清单里可运行的渲染器或 OCR 工具复核，记录命令、区域及结果；若仍不可读，在相应字段说明原因。可用 `--ocr off` 获取纯原生证据。变更解析参数请用新的输出目录。
- 上述 Python 环境缺 PyMuPDF 时，脚本尝试已安装的 Poppler 和 pypdf。若这些也不可用，按资源清单用实际工具打开 PDF；预先写出部分结果，按物理页及原图提供来源。以 README 中的坐标定义核对引擎差异。

## 形成答案

1. 逐项填写当前案例要求。全文解析任务另在输出目录生成可读结构稿，按原页提取标题、作者/单位、摘要、编号章节及层级、正文段落、图表题注、公式编号、脚注和参考文献。按字体、间距与上下文审阅候选标题；分离页眉页脚；处理跨页连段时保留双方原行。问答或字段提取任务直接回答问题，使用原文数值、符号、有效数字和单位。
2. 表格按行表头、各级列表头、单位、值及单元格 ID 取证。ruled_grid 的行列及跨度来自网格线；aligned_text 的列坐标来自文字分布，需要人工视觉核实父表头和合并格。对缺线框、题注在下、空白单元格或图片表，查看裁片，按行列核对后手工补入本次结构稿，标明来源和调整。跨页仅在表号、表头与列位置吻合且有续表证据时合并。相同值出现多次时以表头与单元格位置判定。
3. 公式先找到公式与编号及相邻行。检查原始 span 的字形、字体、基线、字号与原页位置，分清上下标、负号、希腊字母和行号。符号模糊时附局部图和疑点。图像或矢量图以原页、区域、题注和编号引用。可用 `python /skills/weekly-skill/scripts/run.py render --pdf /input/paper.pdf --page 2 --box 40 110 420 250 --png /app/output/detail.png`。示例坐标在具体案例中须换为真实区域。
4. 为实质性答案字段建立“JSON Pointer → 证据 ID 列表”的对应。来源矛盾时同时引用；缺原件、原文未报告、字迹不可辨、运行失败分别说明。成功只用于本次任务已完成且关键字段可核对。计时紧张时优先保存已证实的部分答案，预留至少 90 秒完成组装和检查。

## 保存与核验

写 `/app/work/review.json`，包括 index 中真实的 run_id、按原契约填写的 result（含 case_id）、status（success/partial/undetermined/refused）、citations（JSON 指针映射）、uncertainty 和 changes（数组）。例如对数值字段用 `/measurement/value` 指向真实单元格 ID。引用来自原页视觉检查的内容时，可使用该页 ID，并在输出契约允许的来源字段或 changes 中记录具体区域和转写依据。举例见 README。再执行

```bash
python /skills/weekly-skill/scripts/run.py finish --review /app/work/review.json
```

finish 检查 case 版本、契约和来源 ID，成功后原子写 result.json，并将复核记录存入 evidence/。extract 产生的初始 result.json 是部分结果草稿，必须完成字段组装。若 output_contract 是自然语言、字段描述含嵌套语义，逐项人工核对后再运行检查。如合同禁止空值但材料不足，按合同允许的缺失/拒答表达保存部分结果；在其确实无法表达时保留已证实内容和冲突原因。必要的结构稿或图表文件直接保存在 /app/output，并核对结果中引用的所有路径。
