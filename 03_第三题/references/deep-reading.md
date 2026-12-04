# 限时解析与独立核验

以下命令以 Skill 根目录为当前目录。示例路径可替换为本机路径。

```sh
python scripts/notes_flow.py parse-pdf --source paper.pdf --work work/pdf --pages 1,3-5 --max-pages 2 --page-seconds 8 --total-seconds 25 --tables auto --render
python scripts/notes_flow.py parse-pdf --source paper.pdf --work work/pdf --pages 1,3-5 --max-pages 4 --page-seconds 8 --total-seconds 40 --tables auto --render
python scripts/notes_flow.py index --case case.json --work work/case --pdf-pages 1,3-5 --pdf-max-pages 4 --pdf-total-seconds 40 --brief
python scripts/notes_flow.py anchor --work work/case --id D1 --context 2
python scripts/notes_flow.py visual --work work/case --document D1 --pages 1,3-5 --region 3:50,60,250,300 --overlay
```

`document.json` 包含每个物理页的状态和原件信息。 `document.md` 按实际解析页提供正文和章节标题。 `pdf-resume.json` 保存校验过的中间值。相同源指纹、选页、后端和提取配置可复用完成页，调整时间或页数限额可继续。有意更改解析配置会重新解析。原件发生变化时重建索引并回读锚点。跳页、超时和损坏页保留页槽。命令的 `complete` 指此次选择的页已解析。 `partial` 说明仍有请求页未完成。 `failed` 返回退出码 1。

可把 `document.json` 当作案例材料导入。`outline` 查实际生成的节 ID。回导验证包内签名，锚点指向原 PDF 的文件名、指纹、物理页和坐标。需要重渲染时，把相同 SHA-256 的原 PDF 一并加入案例。 `visual` 区域以显示页的 PDF 点表示，结果同时给未旋转原件的坐标映射。输出包括 PNG、SVG 与开启 `--overlay` 时的标框 PNG。

`--password-env NAME` 和案例索引的 `--pdf-password-env NAME` 只接受环境变量名。由当前环境提供合法密码。提取权限、错误密码和破损的错误可在回执中查到。

依赖使用本地安装。Python 3.8 以上可运行文本流程。建议安装 `PyMuPDF`、`jsonschema`，可选安装 `pdfplumber` 作为候选表格后端。 `--tables auto` 会在原生识别无可信表格候选时尝试后备。 `--tables pdfplumber` 指定后备路径。系统 Tesseract 在 PATH 可用时支持逐词 TSV 和置信度，PyMuPDF 内置 OCR 需要可读的 `.traineddata`。图像原件请用实际语言。 `--ocr off`、`--ocr pages --ocr-pages D1:3`、`--ocr force --ocr-pages D1:3` 和 `--ocr-engine tesseract|pymupdf` 可控制触发。 `--ocr-data PATH` 指定语言模型目录。 `--ocr auto` 根据原生正文和图像范围选页。 OCR 结果与原生层分开，缺少置信度的后端保留空值。

```sh
python scripts/notes_flow.py audit --case case.json --work work/case
python scripts/notes_flow.py repair --case case.json --work work/case
python scripts/notes_flow.py repair --case case.json --work work/case --apply
python scripts/notes_flow.py check-contract --case case.json --work work/case --result output/result.json
```

`standalone-audit.json`、`repair-plan.json` 和 `external-contract-check.json` 保存在工作区。跨页、跨段、跨表或重复候选需要人工回读。修复计划登记采用的真实连续片段和唯一来源，存在错误时不应用。已发布的成品可按原发表版检索，改稿后用新的输出目录发布。查询草稿证据加 `--draft`。契约外部检查验证 JSON 结构，最终 `check` 同时核验底稿、证据、附件和已发表版本。

论文卡的 `canonical_fields` 保留新版六个标准键。旧 `standard_fields` 的对应为 `research_question` 对研究问题，`data_sample` 对 `data_and_materials`，`methods_conditions` 对 `methodology_and_conditions`，`findings` 对 `key_findings`，`premises` 对 `premises_and_assumptions`，`limitations` 对 `limitations_and_scope`。每个新版槽位含陈述、条件（有记录时）、范围、状态、证据和核验状态。契约可以把标准科学字段声明在顶层。声明数组或字符串时，按底稿中的原子主张投影。案例声明 `machine-report.json` 时随主结果提供自动核验收据。
