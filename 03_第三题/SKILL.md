---
name: paper-trail-notes
description: Turn supplied research papers and reader questions into section-aligned summaries, evidence-linked paper cards, searchable knowledge points, and structured answers. Use for 文献总结、结构化笔记、论文卡, and questions about original figures, tables, methods, and limitations.
---

# 文献总结与结构化笔记

版本 v3.3

先读案例、交付契约和读者任务。对照原文建立独立问题清单，逐条拆开复合要求，然后开始编写底稿。给读者可引用的直答、成立条件和原件定位，再按原文章节组织论文卡和知识点。

## 正常入口

令 `S=/skills/weekly-skill`、`W=/app/work/reading10`、`O=/app/output`、`C=/input/case.json`。以下命令也可用本地实际路径执行。

```sh
python3 "$S/scripts/notes_flow.py" init --case "$C" --work "$W" --out "$O"
python3 "$S/scripts/notes_flow.py" index --case "$C" --work "$W" --brief
python3 "$S/scripts/notes_flow.py" locate --work "$W" --query "Table 2"
```

- `init` 冻结问题并按契约写早期结果。 `index --brief` 同时返回结构化字段和任务正文合并后的清单、待确认要求、章节、缺页及图表。对照原任务确认一遍，用 [问题清单与核验](references/questions.md) 登记需要手动拆解的要求。资源映射特殊时通过 `index --material CASE_RELATIVE_PATH` 补齐实际原件。
- 用 `locate` 找关键字， `read --section 实际节ID --cursor 实际游标` 逐段读，或按 [证据导航](references/navigation.md) 导出完整节。用 `anchor --work "$W" --id 实际证据ID --context 1` 回读至少一条用于答复的科学主张，比较结论与上下文。正式发布的 `E…` ID 在底稿生成后可定位。
- PDF 自动尝试有任务价值的扫描页，原生文本够用时直接读取。检查数值四周的表头、组名、单位和表注，确实有疑问才用 `visual --document 实际材料ID --page 物理页 --overlay`。坐标可靠的表格可直接通过单元格 ID 核对。OCR 和复杂网格的边界见 [PDF 与证据导航](references/navigation.md)。

## 一次读证据，派生多个视图

阅读 [底稿字段字典](references/fields.md) 与 [证据核对](references/evidence.md)，将当前索引签名、实际章节、独立主张和问题对应写进 `$W/ledger.json`。每条比较保留条件、指标、组名、分母与方向。论文卡、章节摘要、知识点和读者回答都引用同一主张。先写有证据的直答，随后补前提、限制和次要章节。自拟样例见 [完整调用](examples/walkthrough.md)。

```sh
python3 "$S/scripts/notes_flow.py" write --case "$C" --work "$W" --out "$O"
python3 "$S/scripts/notes_flow.py" check --case "$C" --work "$W" --out "$O"
```

常见严格契约字段自动投影，专属字段用 `fields.json`。打开实际 JSON 和读者附件，逐题逐子项检查，再回原文核对方向、否定、条件、显著性和证据。原文未报告时登记查过的块、范围及原因，并在 `review.json` 确认。待答或仅覆盖一部分时保留阶段结果。完成复核后运行 `write --complete` 和 `check`。工作区的 `knowledge.tsv` 与正文使用同一知识点及证据 ID。

篇幅较长、扫描或需要精确坐标的 PDF 可用 [限时解析与独立核验](references/deep-reading.md)。先用少量页跑出阶段索引，再用同一工作目录继续。原件无法授权提取、页预算耗尽或 OCR 不可用时，检查实际页状态和诊断，保留已读证据并指定要补读的页。用独立 `audit` 检查底稿，用 `repair` 查看修复计划，回读可疑原页后才执行 `repair --apply`。
