# PDF Evidence Reader v1.2.0

用于科研 PDF 的结构解析和原页复核。用 `find` 定位原文，用 `cell` 核对行名、列头、单位和读数，用 `atlas` 或 `render` 对照原页。适用于 Bohrium 阅读 01 和使用相同输入约定的本地任务。

## 运行环境

Python 3.9+。推荐 PyMuPDF 1.24+。它提供裁图、网格、文字坐标与内置 OCR 接口。可选外部 Tesseract CLI 读取词级置信度。没有 PyMuPDF 时，可由 Poppler 的 `pdftotext` 取文、`pdftoppm` 渲染整页，再由 Tesseract 读取扫描页。pypdf 可回退到物理页文字。复杂 JSON Schema 可使用已安装的 jsonschema，普通契约可以用标准库验证。运行期间无需下载依赖。

设置 `TESSDATA_PREFIX` 指向语言数据目录，例如英文的 `eng.traineddata`。Windows 若无法读取含非 ASCII 字符的语言数据目录，在该目录设置 `TESSDATA_PREFIX=.`，其余文件参数传绝对路径。原生和 OCR 使用未旋转裁剪区域的左上角 PDF 点坐标。Poppler 使用显示页坐标，pypdf 仅保留物理页和文字。

依赖独立安装。PyMuPDF 采用 AGPL-3.0 或商业许可，Poppler 采用 GPL-2.0-or-later，pypdf 采用 BSD-3-Clause，jsonschema 采用 MIT，OCR 使用的 Tesseract 及其官方语言数据采用 Apache-2.0。许可与运行环境以安装版本为准。

## 跑通合成案例

在 Skill 目录执行这些命令。示例生成虚构测量数据，第 2 页续表省略列头。期望读数为 `3.75 mV`，单位锚点位于第 1 页，读数锚点位于第 2 页。

```text
python -B examples/make_case.py demo/input
python -B scripts/run.py extract --case demo/input/case.json --work demo/work --out demo/out
python -B scripts/run.py find --out demo/out --phrase "calibration before"
python -B scripts/run.py cell --out demo/out --pdf sample.pdf --row Repeat --column Signal --page 2
python -B scripts/run.py atlas --case demo/input/case.json --out demo/out --pdf sample.pdf --pages 1-2 --embed --html demo/atlas.html
python -B examples/review_demo.py demo/out demo/review.json
python -B scripts/run.py finish --case demo/input/case.json --out demo/out --review demo/review.json
```

打开 `demo/atlas.html`，选择右侧的测量单元格定位原页。单文件图册可独立移动。省略 `--embed` 会生成 HTML 和同级 `atlas-pages/`，移动时需要一起携带。内嵌模式每次最多 24 页、12 MiB PNG，超过时请拆分页范围。其他材料使用自己的 case、task、PDF 与 review。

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

`extract --engine auto|native|poppler|pypdf` 选择 PDF 取文，`--ocr-engine auto|pymupdf|tesseract` 另选 OCR。默认优先原生文字和 PyMuPDF OCR，按已安装版本和语言数据决定能否回退。显式选择 Tesseract 可用 `extract --ocr-engine tesseract --language chi_sim+eng`。配置和页记录提供尝试原因、实际后端与指纹；`--ocr off` 不运行识别。

两行双栏至少需要两组互相对应的行带、稳定列起点和连续留白。逐页 JSON 的 `reading_order_evidence` 保留行 ID、栏缝以及接受或拒绝依据。读序证据不足时按原顺序读，核对旁注、表格和编号列表。

续表先检查相邻物理页、表号、续表标记与题注主题，再比较页宽归一化的列界。默认允许整体横移 1.9% 页宽，残差和相邻列宽变化上限分别为 0.9% 和 1.3%。开放表格用表头和至少两条完整数据行支持内侧栏缝。续页行和值保留本页锚点，继承单位和列头保留原页锚点。

OCR 的跨页搜索返回 `ocr_only`、`mixed_ocr` 或 `ocr_low_confidence` 候选，保留两端原串、物理页、框和置信度。PyMuPDF OCR 的置信度为 null。外部 Tesseract 从 TSV 记录真实词框，最低有效词分低于 75 的行标为待核。若 Poppler 的渲染尺寸与页信息不对应，保留 OCR 文字与像素词框，PDF 点框记为 null。跨页词法判据优先覆盖英语。

`find --phrase "图 1"` 也可查到 `FIG. 1`、`Figure 1` 的相同对象标识。可同时查看正文和附录候选，原始题注不变。用 `cell --table-number A.1` 按印刷表号限制结果。公式可用 `render --pdf paper.pdf --page 4 --out /app/output --evidence 公式ID --png detail.png` 生成裁图并核对来源 PDF。

## 契约和核对

`review.json` 包含 `run_id`、`result`、`status`、`citations`、`uncertainty` 和 `changes`。对本案要求的每个实质字段，用 JSON Pointer 绑定证据 ID。例如 `"/measurement/unit": ["实际表头 ID"]`。可选 `quotes` 的每项包含 `field`、`id`、`file`、`physical_page` 和 `text`，其中 `text` 使用原始证据的逐字子串。以物理页引用，印刷页码和 PDF 页签另存。

`bindings` 可把输出根内非空文件绑定到一个字段。每项包含 `field`、`file` 和 `mode`（`path`、`text` 或 `json`），JSON 模式可加 `source_pointer` 选取子树。用 `files` 额外声明必交文件，也可给 Schema 字段设置 `format: file`。核验失败时在 review 旁写 `finish-errors.json`，已有结果可以继续使用。标准库支持必填字段、嵌套对象与数组、`enum`、`const` 及本地 JSON Pointer 引用。高级组合与其他引用语义依赖 jsonschema，无法校验时会记录具体要求。

契约直接标注 `x-evidence-source` 时，可映射明确的全量结构，例如 `headings`、`body_paragraphs`、`tables`、`formulas`、`figure_table_index` 和 `page_numbers`。抽取覆盖、字段形状与证据均合格时会走同一个 `finish` 校验过程。没有注解时，常规结构字段还需与 task.md 中完整抽取的要求、字段形状和输入范围一致。严格嵌套契约可选择已有证据字段。涉及子集、解释或换算时，按 `scope_reasons` 与 `manual_fields` 核对后再交稿。

原样读数可在 review 中添加 `measurement_checks`。每项给 `cell_id`、`value_field` 和 `unit_field`，两个字段均用 JSON Pointer 表示，并分别引用对应单元格和单位来源。限值、近似值、区间和带误差读数还需给 `kind_field`，区间尾值或误差分别用 `range_end_field`、`error_field`。这项检查读取原串和单位证据，可选 `row_field` 和 `heading_field` 用于核对同值错行和错列。对支持的同量纲 SI 单位，`conversion_checks` 可检查原值、原单位、精确换算系数及依据。其他有范围、四舍五入或偏置要求的换算由 Agent 按任务核对。

## 需要原页判断的情况

查跨页断词时保留带与不带连字符两种匹配，按上下文选择。开放表格、公式、矢量图、低质量扫描和局部跨栏都可能需要视觉核对。证据中的原串和坐标始终保留。依据真实任务检查单位、脚注、否定词与样本条件，再选择成功、部分完成或无法判定。

## v1.3.0 兼容入口

```bash
python -B run.py --input demo/input --work demo/compat-work --output demo/compat-out --lang eng
python -B scripts/atlas.py demo/input/calibration.pdf demo/compat-out/documents/<key>/layout.json demo/atlas.html --pages 1,3-5
python -B scripts/compat_tables.py demo/compat-out/documents/<key>/layout.json --row 'Cabin A' --column 'Voltage'
python -B scripts/case_tools.py check --case demo/input/case.json --result demo/compat-out/result.json
```

在 `extracted.json` 的 `documents` 查看各篇 `layout` 路径。兼容图册的 `--pages` 省略时渲染全篇，每页图像随同一份 HTML 移动。需要查找可从布局命令 `scripts/passage_lookup.py LAYOUT PHRASE` 查整行与跨页断词出处。独立取文可用 `scripts/parse_pdf.py PDF LAYOUT`。

`case_tools.py deliver` 可用 `--json DEST FILE POINTER` 引用输出 JSON 子树，用 `--text DEST FILE` 保留原始文本，用 `--file DEST FILE` 交付相对文件名。`DEST` 可以是字段名或 JSON Pointer，`FILE` 相对结果所在目录。校验失败保留已有结果。

两套入口各自使用独立工作和输出目录。需要指定物理页、严格复核表格续接、OCR 候选、换算与引用时使用 `scripts/run.py`。兼容入口适合需要 `main_result`、阅读稿、布局和原文证据的合同。兼容续表使用列界和数值行判据，遇到同号异题时应回看题注。并排开放表也可能出现在同一物理网格。

### 运行依赖

Python 3.11 已测试。原生取文、网格和图册使用 PyMuPDF，光栅 OCR 使用 Tesseract CLI 和各语言的 tessdata。没有 PyMuPDF 时兼容取文可用 Poppler 的 `pdftotext`，扫描页渲染需要 `pdftoppm`。安装 jsonschema 可使用实际 Schema validator，兼容入口附带有限离线校验，无法确认的关键字会给出问题。增强流程仍支持其原有的 OCR 和 PDF 后端。包仅包含本 Skill 自研源码和合成示例。第三方运行库另行安装，其许可证由各自发行物提供。PyMuPDF 采用 AGPL 或商业许可，Poppler 依发行物采用 GPL，Tesseract 和 tessdata 为 Apache-2.0，jsonschema 和 pypdf 为 MIT/BSD 系列许可，具体使用版本见本地验收报告。
