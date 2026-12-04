# 命题与保护项

先独立从原句和改句写下每个关键分句的主体、对象、比较组、方向、条件、时间、量词、否定范围与证据强度。一个句子里的直接观察和可能解释分别登记。同义中英写法用一致的关系与作用域描述。

| 强度 | 表述 |
| --- | --- |
| 1 | 尚待检验、开放问题 |
| 2 | 可能性或猜测 |
| 3 | 有限支持或观察关联 |
| 4 | 明确观察、较强支持 |
| 5 | 已确立或无保留主张 |

数字只作为编辑者判读的记录。另判断统计显著性、因果、关联、负结果和实验条件。`Only layer A may shrink during cooling` 限定层 A；改为 `Layer A may shrink only during cooling` 则限定时间。可用以下计划条目捕获这一变化。

```json
{"claims":[
  {"before":{"quote":"Only layer A may shrink during cooling","strength":2,
             "relation":"possible-shrinkage","scope":"仅层 A；冷却期间可能收缩"},
   "after":{"quote":"Layer A may shrink only during cooling","strength":2,
            "relation":"possible-shrinkage","scope":"层 A；仅在冷却期间可能收缩"}}
]}
```

优先把改句修回原作用域。若任务明确授权科学更正，用定位到原件的证据解释变化。两侧引语和范围都必须实际回读。下列现象也需要原件裁决。

- `Only membrane P may swell after drying.` 限定对象为膜 P。`Membrane P may swell only after drying.` 限定时间。改回前一种作用域后再检查 `may` 保留。
- “未观察到关联的证据，不能据此排除冷却时有关联”有两个命题。后一句的冷却条件不限定前一句。翻译时分别核对未见证据和不能排除。
- `was associated with` 若改为 `reduced` 就改变了证据性质。观察性比较支持关联的表述，按真实研究设计判定因果。
- 未检出、未达到显著水平、得到等效证据分别对应检测或统计设计。保留原判断性质。
- 相同的一串数字可能换了比较对象。用组别和短引成对核对。
- `[7]` 从观察结果移到机理解释末尾时，检查它在原件中实际支持哪项主张，并把它放回对应分句。嵌套括号、跨段引文和复杂公式依赖人工回读。图 `S2` 与 `Fig. S2` 共享编号时保留两侧实际原文和来源位置。
- 中英互译可能触发语义词或图表标志变化。经核对的等义调整在 `reviewed` 写明原改对应关系和依据。
