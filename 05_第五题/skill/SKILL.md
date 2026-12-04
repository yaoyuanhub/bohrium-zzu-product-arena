---
name: paper-evidence-graph
description: Build, align, extend or query a directed literature evidence graph from independently identified research papers. Use when answers need executable queries and verbatim, paragraph-level citations. 
---

# 文献证据图谱

评测安装目录为 `/skills/weekly-skill`。先打开 `/input/case.json`、`/input/task.md` 和实际论文，在 `/app/work` 写草稿和候选。最终交付 `/app/output/result.json`，沿用输入的 `case_id` 和原输出合同。

1. 运行索引，读工作目录的 `intake-summary.json` 和每篇原文。按「原问题、原文位置、条件与归属、查询、证据缺口」建立覆盖表。核对原论文身份、段落号和各自可读范围。若只有出版商链接，记录无法回查的内容。
2. 按 [工作流程](references/workflow.md) 写第一轮 `candidate.json`，使用 [协议](references/protocol.md) 登记节点、断言、合并决定、查询、文字答复和输出布局。优先抽取两篇各一组实质断言。引用原文连续片段，跨篇分开登记。
3. 运行 build。查看 `validation.json`，按原篇和段号修复证据、关系和查询。保留已核验的小图，再用独立候选目录扩充。
4. 单独运行 check-result。核对 `final-validation.json` 后回放已切换结果。逐个原问题读答复和子图，确认原句能支持科学断言，明确未报告值和适用条件。

```sh
TOOL=/skills/weekly-skill/scripts/graph_tool.py
python -B "$TOOL" index --input-dir /input --output /app/work/material-index.json
python -B "$TOOL" build --candidate /app/work/candidate.json --index /app/work/material-index.json --case /input/case.json --output-dir /app/work/attempt-01
python -B "$TOOL" check-result --case /input/case.json --result /app/work/attempt-01/result.json --graph /app/work/attempt-01/graph.json --queries /app/work/attempt-01/query-results.json --validation /app/work/attempt-01/validation.json --output /app/work/attempt-01/final-validation.json --publish-to /app/output
python -B "$TOOL" check-result --case /input/case.json --replay /app/output
```

标准库支持 Python 3.9+，可离线执行。Windows PowerShell 在路径含中文时可调用 `python -X utf8 -B`。从干净目录运行的命令和教学输出见[例题](examples/USAGE.md)。
