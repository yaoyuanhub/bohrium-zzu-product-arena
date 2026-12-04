# 底稿与问题

底稿为工作目录的 `ledger.json`。使用 [自拟底稿](../examples/ledger.json) 对照字段。

| 字段 | 写入方式 |
|---|---|
| `title`, `identity` | 标题及可回查的作者、日期、版本、语言和页码基准。说明题录缺口。 |
| `index_signature` | 使用 `index` 或 `outline` 返回的签名。输入变化后逐条重审原锚点再更新。 |
| `sections[]` | 用索引的 `id`、`title` 和原始顺序。写 `role`，可补 `status`、目的、方法及实际承接。若保留上级，`parent` 指向最近的保留上级。 |
| `claims[]` | 用唯一 `id` 记录 `section`、`field`、`text`、`conditions`、`state`、`evidence`。建议的 `field` 为研究问题、数据和样本、方法、发现、成立前提、局限。附比较对象、指标、值和单位等实际限定。 `state` 支持 `reported`、`inference`、`conflict`。 |
| `claims[].knowledge[]` | `term`、`original_forms`、`aliases`、`type`、`definition`。不同分析口径保留独立主张。简写清单可用 `terms`。 |
| `answers[]` | `id`、`question`、`claims` 和 `status`。用 `answered`、`partial`、`insufficient` 或 `pending`，后三者须有 `gap`，写出缺口、已查位置和接管点。将复杂问题拆到足以逐项审核。 |
| `gaps[]` | `field`、`state`、`scope`、`reason`、`next`。区分未报告、范围外、不可读、冲突、缺失、工具失败。证据冲突的双方位置写在相应主张中。 |
| `changes[]` | 实际变化和原因，例如表头复核后修正了哪条读数。 |

论文卡沿用 `fields`，另有 `standard_fields` 中的 `research_question`、`data_sample`、`methods_conditions`、`findings`、`premises` 和 `limitations`。全篇任务需要六项都有结论或有据的边界。局部任务只覆盖涉及项。用 `ledger.card_slots` 明确槽位的 `claims`、`scope` 和 `status`。缺报或不适用时用 `not_reported` 或 `not_applicable`，并给 `reason` 和 `locators`（实际查找的块号）。局部范围外可给 `outside_scope` 和理由。

知识点除术语、类型、定义和有证据的别名外，按需明确 `object`、`group`、`indicator`、`denominator`、`conditions` 和 `unit`。相同术语只有在意义与条件也一致时合并，保留所有独立主张和来源。不同条件用不同稳定 ID。JSON、Markdown 与 TSV 通过知识点和证据 ID 互查。

`review.json` 用原任务 SHA-256、索引签名和当前底稿 SHA-256 绑定读者回读。写入实际对照说明。

```json
{
  "task_sha256": "<task.md 的 SHA-256>",
  "index_signature": "<当前 index.signature>",
  "ledger_sha256": "<ledger.json 的 SHA-256>",
  "questions": {"Q1": {"decision": "verified", "location": "task.md 原问题位置", "reason": "实际核对的回答与条件"}},
  "claims": {"C1": {"decision": "verified", "reason": "实际支持主张的来源、条件和读数"}},
  "materials": {"D1:p2": {"decision": "outside_task", "reason": "实际为何不依赖该页"}},
  "accepted_empty": {"optional_comparison": "案例明确允许，且该比较不存在"}
}
```

对已回看原页填写 `inspected` 和区域。用 Python 的 `hashlib.sha256(Path(...).read_bytes()).hexdigest()` 取得指纹。最终输出包含状态、证据和不确定性时以案例字段名称为准。字段形状需要改动时在 `fields.json` 做映射。
