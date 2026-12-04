---
name: paper-evidence-graph
description: Build, align, extend or query a directed literature evidence graph from independently identified research papers. Use when answers need executable queries and verbatim, paragraph-level citations. 
---

# 文献证据图谱 · 独立 v1.1

评测安装目录为 `/skills/weekly-skill`。先打开 `/input/case.json`、`/input/task.md` 和实际论文，在 `/app/work` 写草稿和候选。最终交付 `/app/output/result.json`，沿用输入的 `case_id` 和原输出合同。

1. **读完案例、任务和合同就先写保底结果。** 索引论文之前运行下方 `check-result --initialize`。检查 `/app/work/initial-validation.json`。沿用原案例 ID、必填字段、类型和合同允许的部分态，记录已读任务、论文及证据尚待核实。无法表达合法部分态时，保留工作区诊断并继续阅读。
2. **尽快发布第一份可验小图。** 运行索引并读原文。两篇可读时各提一条能回到原句的实质关系，至少执行三条与原问题相关且表达式不同的查询。只有一篇可用时交付该篇证据和实际查询，写明受影响的原问题。两篇均不可读时保留诚实部分态，并在索引诊断记录原因。按 [工作流程](references/workflow.md) 和 [协议](references/protocol.md) 写草稿，先完成 build、check-result 发布及回放，保存同轮快照。
3. **按原问题扩充并复核。** 在新候选目录登记关系、合并、查询及逐问答复。合同允许时嵌入查询证据，紧凑合同时使用带哈希的同轮引用。复核执行状态、零命中原因、子图及逐字引文，同步切换规定的固定根附件。已有成果在候选未通过时继续使用。

运行预算为 900 秒、64 次模型请求。争取在前 300 秒之内完成首个可验小图，最后约两分钟或八次模型请求留给终检和回放。记录保底结果、首个小图、最终结果各自发布的时间。

```sh
TOOL=/skills/weekly-skill/scripts/graph_tool.py
python -B "$TOOL" check-result --case /input/case.json --initialize /app/output --output /app/work/initial-validation.json
python -B "$TOOL" index --input-dir /input --output /app/work/material-index.json
python -B "$TOOL" build --candidate /app/work/candidate.json --index /app/work/material-index.json --case /input/case.json --output-dir /app/work/attempt-01
python -B "$TOOL" check-result --case /input/case.json --result /app/work/attempt-01/result.json --graph /app/work/attempt-01/graph.json --queries /app/work/attempt-01/query-results.json --validation /app/work/attempt-01/validation.json --output /app/work/attempt-01/final-validation.json --publish-to /app/output
python -B "$TOOL" check-result --case /input/case.json --replay /app/output
```

标准库支持 Python 3.9+，可离线执行。Windows PowerShell 在路径含中文时可调用 `python -X utf8 -B`。从干净目录运行的命令和教学输出见[例题](examples/USAGE.md)。
