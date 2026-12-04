# 数据与命令协议

## 索引

`index --input-dir INPUT --output WORK/material-index.json` 同时生成 intake-summary.json。根目录可信文件名优先。需人工映射的材料用 `--mapping PATH`。映射 file 相对输入根，rows、id、text 和 where 的键使用 JSON Pointer。where 是 JSON Pointer 到预期值的对象。段号为字典键时 id 用 @key，空指针指向当前对象。普通 JATS 用 `{"source_id":"A","file":"paper.xml","format":"jats","missing_id":"xpath"}`，默认按原生段号。XPath 使用位置和元素名。file_sha256 只核验该文件字节。

JATS 图注、表格单元格和脚注附属文字可在索引 attachments 里按 XPath 复查。证据引文使用 paragraphs 收录的段落，直接写在单元格里的数字若没有段落锚点，应说明附属定位并人工核对，或引用同一事实的原文段落。图像链接不提供可见图像本体。

## 草稿

推荐接口使用 papers、nodes、edges、alignments、conflicts、uncertainties、changes 和 queries。篇目按 source_id 登记。节点用 type 与 scope（concept 或 study_specific）。边用 subject、predicate、object、conditions、claim_mode 和 evidence_strength。引文对象用 source_id、paragraph_id、quote，另可带 surface、file、start/end 和 locator。条件须能逐字在候选原引中回查，关系归属按 direct、secondary_report、hypothesis、negative 登记。跨篇概念使用一个公开 ID，内部保留逐篇成员作为边端点。篇源不足以判为同一实例时分别登记。对齐以 node_ids、surfaces、scope 和 rationale 记录，决定为 merged、kept_separate 或 undetermined。

正式工作流中的 conditions 字符串可简要概述原文条件与未报告项，evidence.quote 仍逐字核验。显式结构化 qualifiers 继续要求逐字依据，供精确数值归属和两跳查询比较。已合并概念可在 node_ids 只写一个规范 ID，引文及规范节点都要覆盖所涉篇目。

uncertainties 每项写 id、description 和实际限制，可补 related_ids、category、next_step 与证据。例如 `{"id":"missing-baseline","description":"次篇没有同一划分的基线报告。","next_step":"查阅有相同划分的实验材料。"}`。篇目的可用性写 available、partial、missing 或 unreadable，并与索引诊断核对。

下列旧拼写仍可读取。查询、证据和身份使用同一个校验执行器。

以 [可运行草稿](../examples/draft.json) 为字段示范。status 用 success 或 partial。sources 可省略，由索引注入。节点字段为 id、label、kind、scope、evidence。ID 以篇标识和连字符开始，篇标识中的斜线等非 ID 字符替换为连字符。kind 支持 method、material、task、metric、finding、researcher、sample、model、dataset、condition、quantity、other。scope 用 concept 或 instance。证据为 `["篇标识","段号","连续原文"]`。节点 label 与表面词不同时加第四项填写原文表面词。引文重复时加上下文。字符范围沿用原文，左闭右开。图谱保留原件文件名、位置、两端局部 ID 和规范 ID。

边有 id、from、to、relation、voice、polarity、evidence，可加 qualifiers。限定值为原文片段，允许对象或数组。voice 取 own、cited、hypothesis。polarity 取 affirmed、negated、uncertain。基础关系的方向和允许的 kind 见 [关系定义](../scripts/graph.py)。自定义关系在 relation_defs 声明 meaning、from_kinds、to_kinds。

alignments 写 left、right、decision、reason、evidence，决策取 merge、distinct、unresolved，证据覆盖双方。跨篇实例合并还要 identity.identifier、identity.version 及双侧引文。conflicts 用 id、kind、status、detail、node_ids、edge_ids、evidence。类型为 contradiction、condition_difference、homonym、unresolved，状态为 unresolved 或 resolved_by_source_scope。issues 记录 category、detail、next_step 和 evidence。资料缺失用 missing_material，阅读未完成用 budget。该类问题可省略 evidence，并写清缺项和恢复步骤。changes 记录 action、details、target_ids。

## 查询

查询可用 type 或 mode。neighbors 的 direction 默认 both。paths 可返回同一节点的零跳路径，深度接受 1–8 的整数。结果保留 type、matches、uncertainty，以及实际作用范围、查询表达式和带证据子图。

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

短路径 build 从索引定位案例，仍支持显式 --case。提供 result_layout 时生成 result.json，否则按合同组装实际结果交给 check-result。手工结果中的逐问记录写 question、query_ids、answer，可用 --answers-at 选择非标准位置。build 与 check-result 均要求至少三条已执行且不同的查询。终检失败退出 3，可用 --compat-exit-code 映射为 2。

每条 responses 含 question、query_ids、answer，可加 original_question。result_layout 使用实际字段名和类型。以 `{"$artifact":"graph.json","pointer":"/nodes"}` 引入当前轮次片段。JSON 制品包括 graph.json、query-results.json、answers.json、sources.json、issues.json、changes.json。GraphML 和 Markdown 从同一图生成。

build 和 check-result 都可提供 `--fields FIELD ...`、`--queries-at /pointer`、`--success-value VALUE` 及 `--partial-value VALUE`。候选输出合同状态码，两步使用相同设置。初始检查也接收这些设置。对于不常见的必填字段，可用 `--initialize OUTPUT --initial-layout WORK/initial.json` 提供符合合同的手工部分结果。原文证据、图、查询和答复留空。实际工作说明可用“已读取 case.json、task.md 和输出合同。论文尚未索引，实体、关系、原文证据、查询和逐问答复均待核实。”有长度限制时可用“已读案例、任务和合同。论文与证据待核实。”

能嵌入时，用 `{"$artifact":"query-results.json","pointer":"/queries"}` 交付完整查询行。每行包含原问、表达式、执行状态、命中、子图和原文定位、限制、答复关联。零命中保留运行范围与限制。封闭或紧凑合同若允许一个文本制品引用，在它规定的字段使用 `{"$artifact":"query-results.json","reference":true}`。若它允许含 artifact 和 sha256 的对象，则用 `"reference":"object"`。引用固定同轮完整查询结果和附带的答复、子图与原文。合同若指定只放查询 ID 的数组，仍需在允许的字段中交付该引用。紧凑合同中指向引用字段也可使用 `--queries-at`。回复与查询、或紧凑引用的证据摘要，均以同轮重放核验。

`check-result --replay OUTPUT --case INPUT/case.json` 在锁内读取根结果、校验根制品和快照，随后复查原件和重跑查询。移动输入和输出后将 --case 指向新路径并传 --input-dir NEW_INPUT。case、task 和作者材料字节须与索引一致。通常快照在 `OUTPUT/evidence/<result.json 的 SHA-256>/`。根字节相同而制品变化时，以 `OUTPUT/.active-snapshot.json` 定位活动快照。根目录的 query-results.json 与快照逐字节一致，紧凑引用可以直接从根读取并核对其 SHA-256。

本地 case 可用 root_artifacts 将固定根文件名映射到 graph.graphml、graph.md、query-results.md。发布前冻结同轮结果、附件、摘要和校验。每个根文件用原子替换写入，多文件之间使用锁和持久化切换记录。进程若中途退出，下一次初始化、发布或回放根据实际提交点恢复完整一轮。CLI 读者与发布共用锁，绕过 CLI 的读者在切换期间可能看到新旧文件混合。以回放通过后的文件交给外部读取。
