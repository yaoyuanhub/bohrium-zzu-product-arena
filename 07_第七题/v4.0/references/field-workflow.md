# 字段、放置位置和编号

先读任务、原稿、旧文末表和材料清单。运行 paperflow.py prepare，打开 review.md、fields-index.json 和需要判读的原始页。以下键是用法示例，须换成本案实际的键。默认只使用给定材料。

## 核定出版物与字段

先看 review.md 的冲突与缺漏，以及 field-review.json 中的刊头候选。候选不自动写入书目。在 decisions.json 的 bindings 中用原件路径指到其出版版本。只有题名、DOI 和版本都相符才绑定。若单篇原件包含参考文献，不得用参考文献中的字段代替本篇出版信息。必要时缩小 quote、page 和卡片，检查实际页眉。若无证据，留缺或保留原值并给作者待核说明。

```json
{
  "field_decisions": [
    {"record":"lib1/A","field":"volume","before":"2","after":"7",
     "select":{"card":"实际首部卡片ID","quote":"Volume 7"},"reason":"正式版刊头注明第7卷"},
    {"record":"lib1/A","field":"article-number","select":"lib1/A#number",
     "corroborate":[{"card":"实际刊头卡片ID"}],"reason":"原书目文章号与正式版刊头一致"}
  ],
  "items":[]
}
```

选择其他条目的字段需要同一出版版本。自动拦截错版、错字段、新值与证据不符和互证冲突。馆藏记录提供的值记为沿用输入。来自同一数据库的重复记录不能算独立证实。已有回执可用 `{"receipt":"prepare实际登记的路径"}`，须遵守原题对外部来源的限制。报告保留原 DOI、规范化值、原始作者序列、日期字段路径和文件指纹。卷期角色、文章号和页码分别表示。原文不能唯一解释字段时列为待核。中文或排版不规则的刊头可选相符的结构化出版社记录，或由作者复核。

## 根据条件查某个值

对 CSV、TSV 和 JSON 逐记录查询。嵌套 JSON 继承当前对象的上层条件，不跨兄弟对象。检索返回命中总数、稳定卡片 ID、JSON Pointer 或带表头的行列坐标。

```sh
python -B "$S/paperflow.py" search --case /input/case.json --work "$W" --source results.tsv --field rate --where '{"group":"treatment","visit":"week 8"}'
```

从绑定原件中选择 `{"card":"实际ID","field":"rate","where":{"group":"treatment","visit":"week 8"}}` 作为 links 的 evidence。原件、表内行列和选值在写回时复核。核对单位、分母、方向、效应区间、组间与组内比较。不同数据集不得因值相等而相互补足。派生量要保存操作数和各自单位；同名指标还须解释可比性。群引的每个成员填写 why，必要时拆成邻近的两个引文。

## 放置和重排

1. 对已核实的论断，在 items 的 cite 或 placements 的 links 提供直接证据。也可以只按作者指示插引，在 placements 传入 quote、records 和 reason。这条引文会标为 identity-only。原句重复时用 prefix、suffix 或 occurrence。原文已有标记时用明确的 cite 编辑指定替换。处理过的底稿不要重新作为空白底稿。
2. 纯原生键任务可直接调用 `python -B "$S/markers.py" --draft draft.md --library refs.json --plan placements.json --out placed.md`。计划为数组，每项含 quote、records 和 style，style 可取 pandoc 或 latex。该入口从源文献库核对键，保留原稿、给出放置记录，重复执行相同放置保持幂等。若还要求统一格式或验证实质支持，继续完整工作流。
3. 在默认 paperflow 流程，未手工改动的旧数字引文按旧文末表中的 DOI 或唯一题名恢复身份。在旧表中无足够信息时，仅可用有来源的人工映射，如 `"old_labels":{"main":{"8":"lib1/A"}}`。不要用导入库的顺序猜号。多个分表在 plan-base.json 的 bibliographies 中给出各自 scope 和精确的 body 原文区间，必要时给 body_selector 消歧。缺少唯一身份时冻结受影响范围，保留旧号与旧表，单列待核位置。低层手写计划增加 `"reconcile_old":true` 可启用同一策略。
4. 运行 finish，再独立运行 sync.py verify。核对实际成稿中引用所指、最终库、来源字段、原件位置和样式缩写。对于严格输出合同，按合同交付结果字段，独立账本存放证据。报告中的 partial 保留当前可信成品。精确回读不替代对研究结论的语义判定。

简短的可重现字段演示见 scripts/field_demo.py。运行该文件并指定一个新目录，即会从原始案例生成带正确更正和拒绝错误更正的书目、作者报告和核验结果。
