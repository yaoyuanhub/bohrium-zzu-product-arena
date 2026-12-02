# 最小调用 · 自编示例

在 Skill 根目录下把 examples/source.txt 与任务交给 Agent：“给仪器研究者润色这段英文，保持推断强度，交付干净文本和逐句改动说明。” Agent 读稿并填写编辑计划。examples/plan.json 是这次教学调用的示意决定；真实运行时从实际稿件重新制订。

```sh
python scripts/revise.py examples/source.txt examples/plan.json work/demo
```

示意正文（work/demo/polished.txt）：

> The signals were recorded at 5 kHz (Fig. 1). This pattern may reflect sensor drift [2].

示意逐句记录：

| 位置 | 原文 | 修改后 | 类型及理由 |
| --- | --- | --- | --- |
| P1.S1 | The signals was recorded at 5 kHz (Fig. 1). | The signals were recorded at 5 kHz (Fig. 1). | 主谓一致。复数 signals 对应 were；频率和图号仍修饰 recorded。 |
| P1.S2 | This pattern may reflect sensor drift [2]. | This pattern may reflect sensor drift [2]. | 保留。may reflect 把传感器漂移限定为可能解释，[2] 仍跟随该解释。 |

work/demo/changes.json 保存逐项原句、改句、修改类型、理由、位置与两端短引；review.md 可直接审读。audit.json 中含输入和输出的 SHA-256、本轮词表与样式、逐行触发项及裁决。此例应含 2 行编辑决定、1 行有修改、0 个开放提示。可以把第一句改文中的 5 改为 50 后重跑；如果绑定中的短引已不在改稿，程序将报告 P1.S1 的引用不匹配。要单独检验自动数值告警，可去掉该句 bindings 后试改。

使用原平台案件时，再按其自有合同将实际数据写到 result.json，并执行 check_result.py。示例只演示接口。
