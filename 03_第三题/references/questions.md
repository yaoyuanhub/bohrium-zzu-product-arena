# 问题清单与最终核验

`init` 在底稿前冻结工作区的 `questions.json`。程序合并案例问题字段、编号列表、明确问句与可识别的命令式要求。重复原句保留各自位置，结构化 ID 优先。读一遍 `index --brief` 中的 `pending_requirements` 和 `delivery_constraints`，处理未自动确认的范围。

`questions --case CASE --work WORK` 查看清单。若自动划分不足，在工作区写 `question-splits.json`，用实际任务文件的 SHA-256 及原句片段绑定补充要求，再执行 `questions --refresh --case CASE --work WORK`。例如可补一项复合问题的第二个计算要求。

```json
{
  "task_sha256": "<实际任务 SHA-256>",
  "items": [
    {"id": "Q1.extra", "parent": "Q1", "line": 4,
     "quote": "检验两组差异", "text": "说明是否能检验两组差异", "deliverable": "说明检验结果或证据限制"}
  ]
}
```

补独立问题时省略 `parent`。清单内的原始任务位置和引文必须真实。全篇阅读可指定 `scope: "full"`，并核对六个论文卡槽位。任务修订后执行 `questions --refresh`，查看 `question-revision.json` 的变动和保留 ID。任务 hash 必须更新，已完成版用新输出目录。未受影响的问题仍沿用其 ID 和同一依据。

有 `R-…` 待确认要求时，先打开原任务。如果已经逐项写入答案，在 `review.requirements` 以该 ID 登记 `decision: "covered"`、实际关联的 `questions` 和 `reason`。题意明确排除时使用 `outside_scope` 和具体原因。无法厘清时保留带原因的阶段结果。

## 写入和审核

- `ledger.answers` 按清单登记 `id`、`question`、`status`、`response` 和 `claims`。复合问使用 `parts` 数组，每项有清单子 ID、自己的 `status`、`claims` 及简洁 `response`。程序从各子项补齐父问题的主张列表。
- 若在指定材料内查过仍无法判断，填 `status: "insufficient"`、`gap`（准确回答为何无从判断）、`scope` 和 `searched`（真实已查块 ID 列表）。父问题也可使用该方式。暂未查完用 `pending` 或 `partial`。
- `review.questions` 以 Q ID 和子 ID 为键，每项记录 `decision: "verified"`、`location`、`reason`。从原始任务和材料重新核对各项。可附该清单条目的 `question_sha256` 以识别过期回读。多个不同要求确实共享同组主张时，保留各自的直答，并为各项记录 `shared_evidence_reason`。
- 默认直接核对实际 JSON 中的答案列表。专属契约可在 `review.projection` 登记 Q ID 到最终 JSON Pointer 的路径，例如 `{"Q1":"/main/answer"}`，并让值保留相应的核实文字与条件。最终 Markdown 同样核对每题直答、科学限制和引用。
