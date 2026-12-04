---
name: pdf-evidence-reader
description: 解析科研 PDF 的页面、正文读序、表格、公式和图注。适用于按物理页找证据、核对跨页续表和数值单位、处理扫描页、生成可复核的科研阅读结果。
---

# 科研 PDF 证据解析

## 兼容入口

当任务要求完整原文、标准结构或逐字证据，可从 Skill 根目录运行。默认读取 `/input`，中间稿在 `/app/work`，交付在 `/app/output`。重复 `--pdf` 可按指定顺序选择输入相对路径，重复 `--find` 可查原文。兼容模式使用 Tesseract CLI。

```bash
python3 -B /skills/weekly-skill/run.py --find 'verbatim passage'
python3 -B /skills/weekly-skill/run.py --fields /app/work/fields.json
```

读取 `document.md`、`evidence.json`、`documents/<key>/layout.json` 和同目录的 `layout.tables.tsv`。`<key>` 为 UTF-8 输入相对路径 SHA-256 的前 16 位。正文证据用物理页和行号定位，例如 `p2:l4`。报告 `partial` 时检查 `uncertainty`，契约待补时读取 `/app/work/candidate.json` 和 `/app/work/contract-review.json`。根据任务从原页确认自定义字段，补入 `fields.json` 再运行。

## 增强入口


先读 `/input/case.json`、`/input/task.md` 和实际材料。确定文档范围、指定物理页、需回答的字段与必交文件。执行入口为 `/skills/weekly-skill/scripts/run.py`，中间证据和 review 放在 `/app/work`，实际交付物放在 `/app/output`。

```bash
python3 -B /skills/weekly-skill/scripts/run.py extract
python3 -B /skills/weekly-skill/scripts/run.py find --phrase "需要核对的原文"
```

用 `extract --pdf materials/paper.pdf --pages 2,4-6` 缩小到实际范围。可重复传 `--pdf` 选择多份 PDF。每篇所需页码不同时分别抽取至独立目录并整合真实来源。默认提取预算 650 秒，检查点会保存已完成的页。需要重跑配置不同的 case 时，用新的输出目录。环境提供的取文、渲染和 OCR 命令以 `environment/resources.yaml` 和工具帮助为准。

先看 `evidence/index.json` 的覆盖情况和 `/app/work/contract-review.json` 的契约问题。读 `document.md` 找章节和表格，通过 `layout.json` 找章节、续表、公式、图表指代和跨页候选；再从逐页 JSON 或 `evidence.jsonl` 取得逐字原串与证据 ID。文件名、领域标签和 PDF 页签不构成论文事实的依据。

```bash
python3 -B /skills/weekly-skill/scripts/run.py cell --pdf materials/paper.pdf --row "目标行名" --column "目标列名" --page 2
python3 -B /skills/weekly-skill/scripts/run.py atlas --pdf materials/paper.pdf --pages 2,4 --html /app/work/atlas.html
```

- 表格先确认表号、行名、列头、单位和注释。续页值用续页单元格 ID，单位或列名用原表头 ID。空格、零值、缺测符和限值各按原件记录。若 `cell` 返回多个候选，用物理页、表序号和原页图区分。
- 用 `find` 找同一段落中的相邻行。跨页断词候选提供两端的原文 ID 和两种连字符匹配。看到 `needs_visual_review` 时打开两页核对断词、栏位和 OCR 转写。
- 用 `atlas --embed` 生成可单独移动的图册。点击证据位置或用 `render --pdf /input/materials/paper.pdf --page 2 --box 40 110 420 250 --png /app/work/detail.png` 查看局部。多栏标题、公式上下标、小数点和单位优先回原页。图注与正文提及可在不同物理页。图区未定位时从原图确认。
- 扫描或文本层损坏的区域可能需要 OCR。可用 `--ocr-engine tesseract` 读取实测词框和置信度，或用默认 PyMuPDF OCR。读覆盖标志和失败原因，检查关键值与符号。证据标注原生或 OCR 来源。若无法识别或没有可对齐坐标，在结论中说明影响范围。

抽取后的 `result.json` 可能是检查点。先查 `work/contract-review.json` 的 `finalized`、`scope_reasons` 和 `manual_fields`。用 `work/extracted.json` 的已核实部分与任务要求完成 `/app/work/review.json`。保留原案 `case_id`，按契约填写字段。对每个实质字段添加真实证据 ID，引用优先使用物理页，并为读数和单位分别提供锚点。原样读数可用 `measurement_checks` 连到值格、行名、列头及单位锚点。经过换算的结果保留原值、原单位和换算依据。原文引文与文件绑定格式见 [README.md](README.md)。材料缺失、原文冲突或无法核实的判断按契约标为部分完成或无法判定，写明影响的字段与原因。

```bash
python3 -B /skills/weekly-skill/scripts/run.py finish --review /app/work/review.json
```

检查 `/app/output/result.json` 与任务指定文件。根据校验错误修正 review 后复跑 `finish`。对解释性答案还要用原始材料检查语义和适用条件。
