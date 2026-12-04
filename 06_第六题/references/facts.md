# 用同一测量回查三份文本

为同一对象、指标、方向或条件、统计口径建立一条事实，映射到摘要、结果、表格、图注以及限制说明中每个适用出现处。原稿未改也纳入核查。区分其他比较组、分母或不同物理量，分别建条目。授权并有底稿时纠正原稿误植；材料冲突时保留开放原因。

```json
{
  "facts": [
    {"id":"dry-flow", "context":"滤膜 Z，干燥条件，体积流量",
     "source":{"file":"readings.txt","kind":"supplied-source","line":1,"locator":"原始读数第 1 行",
               "quote":"Filter Z | dry | volumetric flow: 1.25 mL/s","value":"1.25 mL/s"},
     "mentions":[
       {"row":"M0002",
        "before":{"quote":"Flow through filter Z was 1.25 L/s.","value":"1.25 L/s"},
        "after":{"quote":"Flow through filter Z was 1.25 mL/s.","value":"1.25 mL/s"}}
     ]}
  ]
}
```

- `source.file` 在证据根内。转录文件记录原件实际页、表、格位置；底稿短引在指定行或全文唯一。稿内两侧短引在对应行内唯一。短引涵盖完整数量，例如 `≤ 0.6 mS`、`3–5 mV`、`4 out of 12`。漏关系符、只取区间端点或漏分母会打开待核项，即使缩短引文本身能匹配。范围、置信区间和误差值需要回原件判断。
- 表格单位存在表头时，`value` 写纯数字，并给 `unit` 和唯一 `unit_quote`。稿件表头在另一条记录时设置 `unit_row`，前后各读实际表头，源表头则在证据文件内找。
- 只有稿内证据时用 `draft-reference` 并保留外部事实待确认。来源找不到仍可运行其余条目。未映射时可用 `{"facts":[]}`，报告 `no_mapped_facts`。
- `source_vs_draft` 显示原有差异，`draft_vs_edited` 显示本次变化，`source_vs_edited` 显示残留差异。`finding` 区分 `preexisting_conflict`、`introduced_conflict` 和 `corrected_to_source` 等。更正授权和材料权威性留在编辑记录。`equivalent_form` 和 `precision_review` 分别回看等量换算和表示精度。已确认的等量形式在该次出现的 `reviewed` 给一处简明依据。SI 前缀区分大小写，按精确分数计算，百分比与百分点保留独立口径。
- 对 CI、范围、复杂分母、对数、非线性单位、未登记单位、概念性事实和引文关系，记录实际出处并人工复核。量纲相同也须检查概念与统计口径。核对 `open_count` 后，按输出合同写出剩余不确定性。
