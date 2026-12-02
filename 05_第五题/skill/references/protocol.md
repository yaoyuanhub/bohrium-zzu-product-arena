# 索引、抽取与查询协议（v1.1）

## 来源适配

`sources.py inspect FILE` 打印真实 JSON 键及数组形状。读取内容选定映射，索引保留精确文本和原文件定位。mapping.json 形如：

```json
{"sources":[{"source_id":"A","file":"primary-material.json","rows":"/body/paragraphs","id":"/paragraph_id","text":"/text"},{"source_id":"B","file":"secondary-material.json","rows":"/sections/0/paragraphs","id":"/id","text":"/body"}]}
```

此处路径用于说明接口。用 manifest 或材料提供的原始 source_id，若只有 DOI 则以 DOI 作键并说明选择。file 相对输入根，rows 是 JSON Pointer，空字符串指整个文档。id/text 相对单条记录；键控对象以原始段落号为键时 id 可为 `@key`。数组序号不能充当 JATS ID。分章节或分文件可为同一 source_id 添加多个映射，各行复制同一组来源元信息。混合行表用 `"where":{"/source_id":"B"}` 精确分组。可附 doi、title、authors、license、file_sha256。脚本记录实读文件的 SHA-256，区别于出版物或 manifest 中其他表示的哈希。原始 JATS XML 备选映射为 `{"source_id":"B","file":"paper.xml","format":"jats"}`，默认读取自带 id 的 p 元素。对缺原生段号的公开 XML，可增加 "missing_id":"xpath" 保留可直接回查的绝对 XPath。源文件和哈希随结果保留。若分段/编号不一致，回到组织方索引核对；不要新造页码。若结构不规则，在工作区写小型适配器，输出相同的 index.json，并为每行保留原文 file、可回查 locator 和原始段落号；核对每一条转换前后文本与来源。

## Agent 抽取格式

带完整输入与示例断言的文件见 [annotations.json](../examples/annotations.json)。默认三元证据数组为 `[source_id, paragraph_id, "原文连续短引"]`，两个 ID 均为字符串。节点可用第四项记录短引内的精确表面词；省略时整段短引即表面词。优先选择能独立表达科研含义的短句，复制精确 Unicode 与单位。脚本输出的 start/end 为原段落内 Unicode 字符区间 [start,end)，重复片段默认第一处，需消歧时扩大短引。实体可在同一篇以多种表面词出现，同一短引也可支持多条相互独立的事实。

| 对象 | 必填与语义 |
| --- | --- |
| node | id、label、kind、scope、evidence。先按篇建立局部 ID，建议用来源加对象短名；label 可作可读的消歧说明。下方给出一条节点示例。 |
| edge | id、from、relation、to、voice、polarity、evidence；qualifiers 为键到原文连续片段的字典。两个端点先用该篇局部 ID。每条边陈述一个命题，每组实验条件/对照单列。 |
| alignment | left、right、decision、reason、evidence。merge 的 left 为优先保留的已有规范节点，distinct 指证据能区分对象，unresolved 指现有信息不足。每篇至少回指一段能解释判决的原句。 |
| issue | category、detail、next_step、evidence。标明检查过的篇/段范围及影响。缺文件可给空证据。例：not_reported、missing_material、parse_failure、source_conflict、not_comparable。 |

```json
{"id":"a-op","label":"Optical profilometry","kind":"method","scope":"concept","evidence":[["A","p1","Optical profilometry (OP)","OP"]]}
```

kind 可选 method、material、task、metric、finding、researcher、sample、model、dataset、condition、quantity、other。scope 可选 concept（可共享的术语及定义）和 instance（本篇具体样品、样本、模型运行、数据版本、观察或条件）。按实际需求覆盖类型；显著缺失的要求在结果中说明。通用材料与该批材料、指标名称与该次读数分别存储。作者身份如仅有元数据，用 sources 记载作者清单；只有当原文能给出题目要求的定位时才建实质人物节点。跨篇复用具体数据版本或样品时，向 merge 决定加入 identity，例如 {"identifier":"urn:example:dataset-28","version":"v2.1"}。逐篇短引应同时包含该实体的表面词、同一持久标识（URI、DOI、ARK 等）和完整版本。阅读者须确认标识属于该对象，且两方实际复用同一版本。仅有通用数据库名时只合并概念；版本未定写 unresolved。身份不兼容的合并链会被拒绝。

### 有向关系的读法

| 谓词 | from → to |
| --- | --- |
| uses / applies_to | 工作流、研究任务 → 采用的方法/材料；方法 → 实际作用的对象 |
| measures / evaluated_on | 方法或测试 → 测量指标；方法/模型 → 实际评测数据或样本。若 0.64 已建成观测节点，连「指标 → has_value → 0.64」，并绑定评测对象和条件。 |
| compared_with / outperforms | 文中比较对象 → 参照对象；证据支持的优胜者 → 基线。比较本身不推出优胜；记录指标、方向、设置、单位和限定范围。 |
| supports / contradicts | 有直接依据的观察或论据 → 明确命题。跨篇张力优先保留两条篇内断言及 issues 中对应条件。 |
| reports / has_value / under_condition | 有可引用节点的研究/方法 → 结果；指标/观察 → 值；观察 → 条件。单个数值也可记在观测边的 qualifiers.value。 |
| associated_with / defined_as | 论文叙述的关联项 → 被关联项（不蕴含因果）；概念 → 原文明确定义 |
| authored_by / part_of | 作品/相关成果 → 作者；组成部分 → 整体 |

voice 的 own、cited、hypothesis 分别指本研究的陈述、被转述的外部工作、推测。polarity 的 affirmed、negated、uncertain 区分肯定、明确否定和不确定性；推测性边在问题要求「实际证实」时排除。证据类别 direct_report、secondary_report、speculative 表示来源与断言距离，无法代替统计显著性或对实验设计的判断。qualifiers 的值逐项回查 edge.evidence 内原文，可记 metric、baseline、sample、value、unit、split、n、time、setting 等；只填已报告者。标签翻译/说明可在结果解读中提供。

当任务要求专门的科研谓词，可在 annotations.json 的 relation_defs 内声明其有向语义与允许的端点类型，例如 `{"predicts":{"meaning":"模型给出目标量的预测","from_kinds":["model"],"to_kinds":["quantity","metric"]}}`。脚本按声明检查端点并把词表写入图谱，查询同样可使用新谓词。未实施某个比较应作「该比较未实施」记录；不能据此建立「该方法没有优势」的否定断言。

## 可执行查询

questions.json 是对象数组。每项含 id、question、mode，可选 limit_note。使用实际 graph.json 中的规范 ID。
  
| mode | 条件 | 返回 |
| --- | --- | --- |
| edges | filter 精确匹配 from、to、incident、relation、source_id、voice、polarity 及 qualifiers 子集 | 有向断言和两端节点，全部带来源和引文 |
| compare | sources 为需并列的来源列表，filter 同上 | 各篇独立边 ID、每条边的条件及证据；指定篇无命中时保留空组 |
| alignment | 可选 node（规范 ID）、decision | 对齐理由、两边局部编号、规范节点、来自两篇的证据 |
| path2 | from、relations（按方向排序的两个谓词）、可选 to | 同篇、作者自述、肯定极性且限定条件相容的两跳及引文。经过 metric 取 has_value 时，须有起点指向同一局部读数实例的 reports 边；该归属边也进入子图。两跳路径不自动产生因果断言 |

科研问题经常需要多个筛选。用多项查询分别回答下位问题，再结合已执行的结果回答原问题。一个查询命中 negated 或 hypothesis 仅表示「有这样的文本断言」，需按极性与出处作答。无匹配返回 no_evidence；身份待决或部分来源缺项可返回 partial。返回结构含 executed、status、subgraph.nodes、subgraph.edges、alignments、paths、grouped_edge_ids 和 limits。统一图谱另含 sources、coverage、alignment_review、relation_counts。将查询表达式和图谱一起保留即可重放。以 [questions.json](../examples/questions.json) 为可替换模板。
