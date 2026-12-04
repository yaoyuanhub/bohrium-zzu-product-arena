# 默认图谱协议

index 与 build 可处理只有原文和候选的目录。按文件路径排序选择每种独立正文的首份。任一独立正文存在时使用独立正文。仅在两种都不存在时回退到 material.json，标为不完整。正文可递归使用段落、章节或分组。段落索引保留实际篇标识、段号、正文与源文件名。索引报告区分不可读、空正文和同键异文。正式工作流使用 [原件与发布协议](protocol.md) 校验完整材料指纹和相对源位置。

候选必填 case_id、status 和 papers、nodes、edges、alignments、conflicts、uncertainties、changes、queries 八类数组。ID 用 ASCII 字母或数字开头，其余可用字母、数字、点、下划线、冒号、连字符。记录字段见 [教学候选](../assets/synthetic-candidate.json)。

| 记录 | 内容 |
| --- | --- |
| 篇目 | 唯一 source_id。availability 取 available、partial、missing、unreadable，可用是默认值。DOI 相同只登记为同篇。 |
| 节点 | id、label、type、scope、aliases、evidence。scope 取 concept 或 study_specific。规范概念可带两篇证据。 |
| 边 | id、subject、predicate、object、conditions、claim_mode、evidence_strength、evidence。conditions 可概述原文限制，未报告写出边界。claim_mode 取 direct、secondary_report、hypothesis、negative，evidence_strength 取 direct 或 indirect。 |
| 对齐 | scope 取 cross_paper 或 within_paper，decision 取 merged、kept_separate、undetermined。写至少两个 surfaces、node_ids、rationale 和 evidence。merged 指向一个规范节点，并核对节点证据覆盖对齐的源篇，kept_separate 保留至少两个。 |
| 冲突 | id、kind、description、status、evidence，可补 node_ids 与 edge_ids。kind 取 contradiction、condition_difference、homonym、unresolved。状态为 unresolved 或 resolved_by_source_scope。 |
| 不确定性 | id、description，可补 related_ids。 |
| 变化 | action、details、可选 target_ids。动作包括 initial_build、retained、added、removed、merged、kept_separate、conflict_recorded。 |

证据含 source_id、paragraph_id、quote。只能折叠空白，原标点和大小写保留。build 保留候选节点、边及顺序，编译图时移除 queries。validation.json 记录八类计数、证据覆盖和实际查询，增量检查给出保留、增添和移除的 ID。

查询写唯一 id、question、type 和对应参数。search_nodes 用 text，可加 node_type 与 source_id。neighbors 用 node，可加 in/out/both、predicate、source_id。paths 用 from 与 to，可加 directed 和 1 至 8 的 max_depth。find_relations 用 predicate、text、source_id、claim_mode 中至少一项。查询结果逐条保留执行状态、命中、有证据的子图和缺口。默认终检读原合同字段及类型，并检查查询 ID 出现在结果里。正式工作流用严格终检和回放复核科学答复与同轮引文。
