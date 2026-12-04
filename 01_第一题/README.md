# PDF Evidence Reader v1.1.0

用于科研 PDF 的结构解析和原页复核。用 `find` 定位原文，用 `cell` 核对行名、列头、单位和读数，用 `atlas` 或 `render` 对照原页。适用于 Bohrium 阅读 01 和使用相同输入约定的本地任务。

## 运行环境

Python 3.9+。推荐 PyMuPDF 1.24+。PyMuPDF 提供裁图、网格与文字坐标，可用其 Tesseract 接口配合已有语言数据执行 OCR。Poppler 的 `pdftotext` 和 pypdf 可作为文字回退。复杂 JSON Schema 可使用已安装的 jsonschema，普通契约可以用标准库验证。运行期间无需下载依赖。

设置 `TESSDATA_PREFIX` 指向语言数据目录，例如英文的 `eng.traineddata`。Windows 若无法读取含非 ASCII 字符的语言数据目录，在该目录设置 `TESSDATA_PREFIX=.`，其余文件参数传绝对路径。原生和 OCR 使用未旋转裁剪区域的左上角 PDF 点坐标。Poppler 使用显示页坐标，pypdf 仅保留物理页和文字。

依赖独立安装。PyMuPDF 采用 AGPL-3.0 或商业许可，Poppler 采用 GPL-2.0-or-later，pypdf 采用 BSD-3-Clause，jsonschema 采用 MIT，OCR 使用的 Tesseract 及其官方语言数据采用 Apache-2.0。许可与运行环境以安装版本为准。

## 跑通合成案例

在 Skill 目录执行这些命令。示例生成虚构测量数据，第 2 页续表省略列头。期望读数为 `3.75 mV`，单位锚点位于第 1 页，读数锚点位于第 2 页。

```text
python -B examples/make_case.py demo/input
python -B scripts/run.py extract --case demo/input/case.json --work demo/work --out demo/out
python -B scripts/run.py find --out demo/out --phrase "calibration before"
python -B scripts/run.py cell --out demo/out --pdf sample.pdf --row Repeat --column Signal --page 2
python -B scripts/run.py atlas --case demo/input/case.json --out demo/out --pdf sample.pdf --pages 1-2 --html demo/atlas.html
python -B examples/review_demo.py demo/out demo/review.json
python -B scripts/run.py finish --case demo/input/case.json --out demo/out --review demo/review.json
```

打开 `demo/atlas.html`，选择右侧的测量单元格定位原页。移动图册时同时携带 `atlas-pages/`。其他材料使用自己的 case、task、PDF 与 review。

## 产物

| 路径 | 内容 |
| --- | --- |
| `out/evidence/index.json` | 输入指纹、物理页、覆盖状态、问题和各文档产物 |
| `out/document.md` | 顺读稿、正文块与表格锚点 |
| `out/evidence/<id>/pNNNN.json` | 原始行、显示行、版面顺序、坐标、表格、公式和区域 |
| `out/evidence/<id>/layout.json` | 全文结构、图表索引、续表及其拒绝原因、跨页断词 |
| `out/evidence/<id>/reading.md` | 含行 ID 与角色的顺读稿 |
| `out/evidence/<id>/tables.tsv` | 物理单元格和按视觉行拆出的值、列名与单位 |
| `out/evidence/<id>/evidence.jsonl` | 可逐行检索的证据记录 |
| `work/extracted.json`、`work/contract-review.json` | 可填字段、缺失项、覆盖及形状问题 |
| `out/result.json` | 抽取检查点或已通过 `finish` 的结果，以索引中的 `result_status` 区分 |

## 读序、续表与 OCR

两行双栏至少需要两组互相对应的行带、稳定列起点和连续留白。逐页 JSON 的 `reading_order_evidence` 保留行 ID、栏缝以及接受或拒绝依据。读序证据不足时按原顺序读，核对旁注、表格和编号列表。

续表先检查相邻物理页、表号、续表标记与题注主题，再比较页宽归一化的列界。默认允许整体横移 1.9% 页宽，残差和相邻列宽变化上限分别为 0.9% 和 1.3%。开放表格用表头和至少两条完整数据行支持内侧栏缝。续页行和值保留本页锚点，继承单位和列头保留原页锚点。

OCR 的跨页搜索返回 `ocr_only`、`mixed_ocr` 或 `ocr_low_confidence` 候选，以及每端的坐标和词形。现用 PyMuPDF OCR 接口没有词置信度，记录 `confidence: null`。含 OCR 的候选均需核对原图，词法判据优先覆盖英语，适用于清楚可见的行末连字符。

## 契约和核对

`review.json` 包含 `run_id`、`result`、`status`、`citations`、`uncertainty` 和 `changes`。对本案要求的每个实质字段，用 JSON Pointer 绑定证据 ID。例如 `"/measurement/unit": ["实际表头 ID"]`。可选 `quotes` 的每项包含 `field`、`id`、`file`、`physical_page` 和 `text`，其中 `text` 使用原始证据的逐字子串。以物理页引用，印刷页码和 PDF 页签另存。

`bindings` 可把输出根内非空文件绑定到一个字段。每项包含 `field`、`file` 和 `mode`（`path`、`text` 或 `json`），JSON 模式可加 `source_pointer` 选取子树。用 `files` 额外声明必交文件，也可给 Schema 字段设置 `format: file`。核验失败时在 review 旁写 `finish-errors.json`，已有结果可以继续使用。标准库支持普通字段和 `const`，高级组合与本地引用依赖 jsonschema。

契约直接标注 `x-evidence-source` 时，可映射明确的全量结构，例如 `headings`、`body_paragraphs`、`tables`、`formulas`、`figure_table_index` 和 `page_numbers`。抽取覆盖、字段形状与证据均合格时会走同一个 `finish` 校验过程。没有注解时，常规结构字段还需与 task.md 中完整抽取的要求、字段形状和输入范围一致。严格嵌套契约可选择已有证据字段。涉及子集、解释或换算时，按 `scope_reasons` 与 `manual_fields` 核对后再交稿。

原样读数可在 review 中添加 `measurement_checks`。每项给 `cell_id`、`value_field` 和 `unit_field`，两个字段均用 JSON Pointer 表示，并分别引用对应单元格和单位来源。限值、近似值、区间和带误差读数还需给 `kind_field`，区间尾值或误差分别用 `range_end_field`、`error_field`。这项检查读取原串和单位证据，经过换算的值由 Agent 按任务另行核对。

## 需要原页判断的情况

查跨页断词时保留带与不带连字符两种匹配，按上下文选择。开放表格、公式、矢量图、低质量扫描和局部跨栏都可能需要视觉核对。证据中的原串和坐标始终保留。依据真实任务检查单位、脚注、否定词与样本条件，再选择成功、部分完成或无法判定。
