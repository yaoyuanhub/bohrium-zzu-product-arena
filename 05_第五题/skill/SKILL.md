---
name: paper-evidence-graph
description: Build and query directed evidence graphs from independent research papers, with verbatim source citations and replayable case deliverables.
---

# 阅读15｜文献知识图谱构建 · 独立 v1.3

用户需要跨篇对齐、追踪证据或实际查询科研图谱时使用。原件中的篇、段、条件、语气与研究对象是事实依据。

## 正式案例

1. 读取 `/input/case.json`、`/input/task.md`、资料清单和两篇原件。在读取论文前初始化符合原合同的部分结果，列清待查证据。缺少合法部分态时保存工作诊断。重复启动保留已发布成果。
2. 使用带 `--workflow` 的索引记录原件指纹，逐篇读原文。先为每篇各建一组实质关系，实际执行至少三条不同且有用的查询。一篇缺失时只用可读篇并解释影响，证据不足时保留初始结果。
3. 按原问整理出处、条件、归属和缺证。把结构化候选和原合同输出写到独立候选目录，先 build，再严格检查、发布并回放。没有 `result_layout` 时手工写实际结果，逐问给 question、answer、query_ids。扩图时把上一轮图作为 `--previous-graph`，失败时保留上一通过轮。
4. 首份小图争取在 300 秒内发布，整轮预算为 900 秒和 64 次请求。末段留给终检、回放和填写实际边界。根文件含图谱、查询、两份校验报告和要求的固定附件。

```sh
TOOL=/skills/weekly-skill/scripts/graph_tool.py
python3 -B "$TOOL" check-result --case /input/case.json --initialize /app/output --output /app/work/initial-validation.json
python3 -B "$TOOL" index --workflow --input-dir /input --output /app/work/material-index.json
python3 -B "$TOOL" build --workflow --candidate /app/work/candidate.json --index /app/work/material-index.json --output-dir /app/work/attempt-01
python3 -B "$TOOL" check-result --strict --case /input/case.json --result /app/work/attempt-01/result.json --graph /app/work/attempt-01/graph.json --queries /app/work/attempt-01/query-results.json --validation /app/work/attempt-01/validation.json --output /app/work/attempt-01/final-validation.json --publish-to /app/output
python3 -B "$TOOL" check-result --case /input/case.json --replay /app/output
```

根 DOI、题名、作者仅用于主篇，次篇从自己的记录确定。合并有双方证据的共享概念，保留同名异物。边保持原方向、篇源、条件和语气，引文只能按原句逐字回查。查询零命中写已查范围与缺证，路径只描述图结构。用 [工作流程](references/workflow.md) 和 [原件与发布协议](references/protocol.md) 处理映射、部分态及移目录后的指纹回放。

## 基础命令

从任意工作目录均可用绝对路径。默认 index 和 build 可读取没有 case.json 或 task.md 的教学材料。build 只产生候选图和实际查询。写出原合同 result.json 后，check-result 核验原字段、类型、查询 ID 和状态。正式交付使用上面的严格工作流。

```sh
python3 -B "$TOOL" index --input-dir /input --output /app/work/material-index.json
python3 -B "$TOOL" build --candidate /app/work/candidate.json --index /app/work/material-index.json --output-dir /app/work/attempt-01
python3 -B "$TOOL" check-result --case /input/case.json --result /app/work/attempt-01/result.json --graph /app/work/attempt-01/graph.json --queries /app/work/attempt-01/query-results.json --validation /app/work/attempt-01/validation.json --output /app/work/attempt-01/final-validation.json
```

成功退出 0，已诊断的默认调用失败退出 2。标准库支持 Python 3.9+。见 [三件虚构样例](references/minimal-example.md) 和 [默认字段及查询协议](references/graph-format.md)。
