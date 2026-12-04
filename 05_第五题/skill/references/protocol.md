# 数据与命令协议

## 索引

`index --input-dir INPUT --output WORK/material-index.json` 同时生成 intake-summary.json。根目录可信文件名优先。需人工映射的材料用 `--mapping PATH`。映射 file 相对输入根，rows、id、text 和 where 的键使用 JSON Pointer。where 是 JSON Pointer 到预期值的对象。段号为字典键时 id 用 @key，空指针指向当前对象。普通 JATS 用 `{"source_id":"A","file":"paper.xml","format":"jats","missing_id":"xpath"}`，默认按原生段号。XPath 使用位置和元素名。file_sha256 只核验该文件字节。

## 草稿

以 [可运行草稿](../examples/draft.json) 为字段示范。status 用 success 或 partial。sources 可省略，由索引注入。节点字段为 id、label、kind、scope、evidence。ID 以篇标识和连字符开始，篇标识中的斜线等非 ID 字符替换为连字符。kind 支持 method、material、task、metric、finding、researcher、sample、model、dataset、condition、quantity、other。scope 用 concept 或 instance。证据为 `["篇标识","段号","连续原文"]`。节点 label 与表面词不同时加第四项填写原文表面词。引文重复时加上下文。字符范围沿用原文，左闭右开。图谱保留原件文件名、位置、两端局部 ID 和规范 ID。

边有 id、from、to、relation、voice、polarity、evidence，可加 qualifiers。限定值为原文片段，允许对象或数组。voice 取 own、cited、hypothesis。polarity 取 affirmed、negated、uncertain。基础关系的方向和允许的 kind 见 [关系定义](../scripts/graph.py)。自定义关系在 relation_defs 声明 meaning、from_kinds、to_kinds。

alignments 写 left、right、decision、reason、evidence，决策取 merge、distinct、unresolved，证据覆盖双方。跨篇实例合并还要 identity.identifier、identity.version 及双侧引文。conflicts 用 id、kind、status、detail、node_ids、edge_ids、evidence。类型为 contradiction、condition_difference、homonym、unresolved，状态为 unresolved 或 resolved_by_source_scope。issues 记录 category、detail、next_step 和 evidence。资料缺失用 missing_material，阅读未完成用 budget。该类问题可省略 evidence，并写清缺项和恢复步骤。changes 记录 action、details、target_ids。

## 查询

| mode | 参数 |
| --- | --- |
| search_nodes | text；可选 node_type、source_id |
| neighbors | node、direction 为 in/out/both；可选 predicate、source_id |
| paths | from、to；可选 max_depth 1–8、directed、predicate、source_id |
| find_relations | predicate、text、source_id、claim_mode 中至少一项 |
| edges | filter，可含 from、to、incident、relation、source_id、voice、polarity、qualifiers |
| compare | sources 为至少两篇；可选 filter |
| alignment | 可选 node、decision |
| path2 | from、顺序固定的两个 relations；可选 to、source_id |

每条查询带 id 和 question。名称歧义时返回候选和引文后按唯一 ID 重查。路径保持边所示方向、语气和归属。path2 只连接同篇作者肯定断言。末跳使用 has_value 时还须有起点到同一局部读数的 reports 边。compare 返回逐篇命中组，空组保留。find_relations 的 claim_mode 可写 own、secondary_report、hypothesis、negative、affirmed 或 uncertain。

## 合同、结果及回放

每条 responses 含 question、query_ids、answer，可加 original_question。result_layout 使用实际字段名和类型。以 `{"$artifact":"graph.json","pointer":"/nodes"}` 引入当前轮次片段。JSON 制品包括 graph.json、query-results.json、answers.json、sources.json、issues.json、changes.json。GraphML 和 Markdown 从同一图生成。

build 和 check-result 都可提供 `--fields FIELD ...`、`--queries-at /pointer`、`--success-value VALUE` 及 `--partial-value VALUE`。先让候选输出自己的合同状态码，再通过两步使用相同设置。对于按合同放在字符串或其他形状里的答复，显式以空查询指针跳过查询数组定位，依旧逐条实跑并校验文字答复。标记有严格嵌套约束的结构使用 schema 契约，项目涵盖必填、类型、枚举、长度、数值范围、封闭属性。报告列出需人工复核的其他描述或关键字。

`check-result --replay OUTPUT --case INPUT/case.json` 读取根字节和证据目录，复查原件哈希并重放候选。若本地 case 明定根级分享附件，可用 root_artifacts 将根文件名映射到 graph.graphml、graph.md、query-results.md。固定名字若已存在且内容不同，请为新版本使用独立输出目录。
