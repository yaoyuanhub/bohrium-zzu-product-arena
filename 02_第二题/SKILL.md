---
name: paper-translation
description: 翻译科研论文全文或指定页段，生成可回查的双语对照，统一专业术语，并核验已有译稿的术语、数值、公式、引文和证据定位。
---

# 科研文献翻译 v1.0.3

先读 /input/case.json、实际 task.md 和原始材料，确定语向、页段范围、任务词表、已有译稿和输出契约。读取 environment/resources.yaml 时按它所在目录解析相对路径。以原件确认题名、学科和事实。只要求摘要、问答或计算复现时，按实际要求交付。Bohrium 从 /app/submission/SKILL.md 接收入口，把资源安装到 /skills/weekly-skill。用 /app/work 保存中间记录，在 /app/output 交付实际 result.json 和案例规定的附件。

1. 用 start 录入真实契约，尽早留下合法部分状态。read_source.py 提取文字草稿；核对物理页数、范围首末页、低文本量及可疑字形。有读序疑问处、表格、题注和公式回到渲染原页。编写 source_segments.jsonl，分别登记标题、摘要、正文、列表、题注、表格、公式、脚注、书目及范围内的页码。跨页段保留起点 ID 和各页定位。排除重复运行页眉页脚时登记原文、位置和理由。扫描页用可用的渲染或 OCR 工具核对，仍缺失的单元保留在清单中。
2. 冻结前确认 ID 与证据，用 glossary.tsv 锁定任务术语、原文别名、缩写和出处。已有清单时 start --inventory 可一步初始化。前 8 次模型请求内确定范围、清单和初始词表，清单可用即开始翻译。
3. 用 next 按原文顺序取批，查看前文末句、术语与诊断。英语通常每批 400–700 词，以段落为界。短任务可单批完成。只回传本批译段及证据。每段写 glossary_ids 和 translation_note。核对指代、否定、例外、比较、量值与对照组及其条件；跨段指代记录 antecedent 原文 ID。照录公式和书目等时用 preserved 并给理由。格式错误或截断先重试一次，再缩小批次。
4. 用 translation.jsonl 和 qa_report.json 做全篇回查。术语修订时保留 ID，旧译名即使包含新译名也要核对。出现 semantic_polarity_binding 时，按原译短句确认具体实验组的谓词和肯否。按原料逐句核对复杂否定、显著性和条件。到 600 秒或 48 次请求进入完成优先阶段，暂停扩词、润色与可选复核，先补必译段和必填字段。到 820 秒结束新增模型请求，留余量给核验、渲染和落盘。总预算是 900 秒、64 次请求，每次含推理 16,384 tokens。能读取框架累计请求计数时用 --request-count 传入实测值，计数含重试。
5. 查实际契约、状态、正文和附件。要求可编辑 Office 时制作实物并检查实际 PDF 或 PNG 预览。确认原文范围、科学事实和可读性后运行 finish --confirmed。存在缺口时交付真实部分结果与未完成 ID。

```sh
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT start --case CASE --glossary TERMS
python "$SKILL/scripts/read_source.py" SOURCE DRAFT
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT freeze VERIFIED_INVENTORY
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT next --size 6 --word-budget 550
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT apply BATCH
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT finish --confirmed
```

替换路径占位符，初始词表可选。中断时按同一 WORK 的 checkpoint.json 续跑，refresh 可重建派生文件。契约无有效候选时保留上一份有效 result.json。查看[工作流](references/workflow.md)及[离线示例](examples/README.md)。

已具备 JSONL 台账时，使用独立审计入口核对位置、译注、术语、保护项与肯否，生成报告和按原文排序的双语稿。

~~~sh
python "$SKILL/scripts/audit_translation.py" --source WORK/source_segments.jsonl --translation WORK/translation.jsonl --glossary WORK/glossary.tsv --report QA/audit.json --render QA/bilingual.md --strict
~~~

独立入口的退出码和警告级别见[独立审计](references/workflow.md#独立-jsonl-审计)。需核对原文清单时提供实际 --source。

## 工具故障时继续交付

Python 或审计脚本无法执行时，打开已保存清单或用实际原页按同样字段建立清单。用文本编辑器逐批补写 translation.jsonl，保留原文、原 ID、位置、词表 ID 和译注。核对原文范围、顺序、保护项、术语、肯否条件和数字归属。无法从可用页面图像读出的单元标为 unreadable，写明原因，继续处理可读段。按[手工续译步骤](references/workflow.md#手工续译)写双语稿、核验记录与恢复点。只有人工核对符合原始契约时才更新 result.json，否则保留此前有效结果。
