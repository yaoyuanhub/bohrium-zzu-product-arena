# 结果契约与证据账本

先读原 case_id、output_contract 和 task.md。保留标识值和类型、嵌套层级、枚举、允许路径和内容形式。用 contract.py inspect 确定可机械检查的模板或 schema。任何原材料引用单独根据其输入根核实。检查输出路径须使用契约指定的指针或显式 artifact schema。result.json 与编辑件在 /app/output，临时清单和检查报告在 /app/work。

工作账本至少有四种信息。来源有 file、at、quote，长链条附版本、读取方式和原页；事实记录阶段、对象、原值及候选或生效角色；主张有唯一 id、在成稿恰出现一次的 text、有顺序的 sources；缺口记录影响位置、已查材料、当前可写内容和最小补件。工作账本与案例结果可按需要分别组织。

coverage 为六要素对象。每行写 task_requirement（原任务定位及动作）、status 和独立的 claims。addressed 要有成稿与证据。limited 与 not_applicable 要给具体 reason，可以引用已经写出的部分。claim 可用 artifact 指向输出根下单独的文本表格或正文，使用与目标文件完全一致的 text。工具返回产物名、行、位置和原件锚点。单一位置覆盖多类时说明 shared_evidence_reason，人工复核重复出处。源格式需人工查阅时在 source 写 manual_source 为 true，并保留 at、quote、版本和页或图表定位。可选 target_ref、same_passage、scope、run_identity、numbers、quantities 和 derived 见工具文档。所有源索引从 1 起。

将 schema 声明的 artifact-path 与 source-path 分别对照输出根及输入根。schema 也可明确使用 x-artifact、x-source 和 x-extensions。没有声明路径角色时可用对应 JSON Pointer 显式指定。数组中的列表路径逐一检查，内嵌全文保留原合同的字符串结构。复杂条件、自然语言、实际可编辑性及预览质量另设人工记录。

[合成账本](../examples/ledger.json) · [合成结果](../examples/result-template.json)
