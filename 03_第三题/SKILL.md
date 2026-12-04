---
name: paper-trail-notes
description: Turn supplied research papers and reader questions into section-aligned summaries, evidence-linked paper cards, searchable knowledge points, and structured answers. Use for 文献总结、结构化笔记、论文卡, and questions about original figures, tables, methods, and limitations.
---

# 文献总结与结构化笔记

先读案例、交付契约和读者任务，编号记录所有问题。给读者可引用的直答、成立条件和原件定位，再按原文章节组织论文卡和知识点。使用任务要求的语种，保留原有变量名、数值、量纲与必要短引。

## 正常入口

令 `S=/skills/weekly-skill`、`W=/app/work/reading10`、`O=/app/output`、`C=/input/case.json`。以下命令也可用本地实际路径执行。

```sh
python3 "$S/scripts/notes_flow.py" init --case "$C" --work "$W" --out "$O"
python3 "$S/scripts/notes_flow.py" index --case "$C" --work "$W"
python3 "$S/scripts/notes_flow.py" outline --work "$W"
python3 "$S/scripts/notes_flow.py" locate --work "$W" --query "Table 2"
python3 "$S/scripts/notes_flow.py" read --work "$W" --section D1.S003 --max-chars 8000
```

- 解析前运行 `init`。若契约允许，保存合法的部分结果。否则按 [运行与契约](references/runtime.md) 查看 `partial.json`，保留阶段诊断，再继续解析。
- 按任务确认材料清单。遇到平台自定义字段，用 `index --material CASE_RELATIVE_PATH` 逐一补充实际原件。查看解析警告和章节树。收到 `next` 时以 `read --cursor` 续读，或打开 `reading.txt`。检索命中后前后回读，核对定义、表头、组别和例外。
- PDF 优先读对应物理页上的完整表或目标图区。用 `visual --document D1 --page 6` 渲染，按需添加 `--ocr eng`。回看原件校对 OCR、印刷页码、变量、负号、单位和表注。版面或取值不可判定时标记范围与接管位置。

## 一次读证据，派生多个视图

阅读 [底稿字段字典](references/fields.md) 与 [证据核对](references/evidence.md)，将当前索引签名、实际章节、独立主张和问题对应写进 `$W/ledger.json`。每条比较保留条件、指标、组名、分母与方向。论文卡、章节摘要、知识点和读者回答都引用同一主张。先写有证据的直答，随后补前提、限制和次要章节。自拟样例见 [完整调用](examples/walkthrough.md)。

```sh
python3 "$S/scripts/notes_flow.py" write --case "$C" --work "$W" --out "$O"
python3 "$S/scripts/notes_flow.py" check --case "$C" --work "$W" --out "$O"
```

对严格案例用 `fields.json` 投影必填字段，指定附件从工作区交付。打开实际 JSON 和读者附件，逐题检查内容；再逐条回读原件，检查方向、否定、条件、显著性和证据的覆盖范围。记录判断及来源到 `review.json` 后运行 `write --complete`，再执行 `check`。找不到数据时说明实际查过的材料、缺口和可接管位置，并保留阶段结果。接近时限优先复核已回答的主问题并落盘。
