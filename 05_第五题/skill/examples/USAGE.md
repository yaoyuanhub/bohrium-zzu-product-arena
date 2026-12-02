# 最小调用与参考结果

这组自编光学轮廓测量教学材料只演示接口。A、B 各自有 p1、p2，A 另有 p3。papers.json 模拟一张含两篇文章的段落表，mapping.json 使用 sid 分组。在 Skill 根目录运行以下命令，输出写入当前工作目录的 demo-out。Python 3.9 或更新版本即可；无需安装依赖。

```sh
python scripts/sources.py index examples examples/mapping.json demo-out/index.json
python scripts/graph.py demo-out/index.json examples/annotations.json demo-out/graph.json
python scripts/query.py demo-out/graph.json examples/questions.json demo-out/queries.json
python scripts/caseio.py assemble examples/case.json demo-out/result.json --template examples/result-layout.json
python scripts/caseio.py check examples/case.json demo-out/result.json
```

预期索引为两篇、五段。六个局部节点合并为四个规范节点，保留四条边、两次概念合并和一次样品区分。下表为示例输出的摘录，完整子图由命令生成。

| 实际查询 | 状态及命中 | 回查 |
| --- | --- | --- |
| q1，A 的 OP 用在哪个样品 | supported，a1，玻璃台阶标准样品 | A / p1，“plate P, a glass step standard” |
| q2，两篇的高度与温度 | supported，A 的 a2 为 12 µm、21 °C；B 的 b2 为 9 µm、28 °C。样品不同。 | A / p2，“12 µm at 21 °C”；B / p2，“at 28 °C”及“9 µm” |
| q3，两篇 plate P 的身份 | supported，a-p 与 b-p 保留区分，未生成等价边 | A / p1 记载 glass；B / p1 记载 polymer |
| q4，有无优于其他方法的报告 | no_evidence，子图为空 | 在已抽取的两篇断言中查询 a-op 的 own / outperforms，无命中 |

可替换 papers.json 和 mapping.json 验证新的文本结构。另给真实论文使用时，Agent 须重新阅读正文、写入局部节点和断言、设计对应本案问题的查询。示例中的数量、材料名称和查询 ID 只适用于本教学语料。

## 复核约束是否起作用

在工作区复制 annotations.json，只把 a-p 与 b-p 的 decision 从 distinct 改成 merge，沿用相同的 demo-out/index.json 重新运行 graph.py，把目标改为临时文件。应返回非零退出码和 `Cross-source instance merge`。这对样品提供了相同表面词、不同对象的可重放反例。另可保留原始对齐，只将 a2 的温度从 21 °C 改成 77 K，保留原句，再编译会在 a2 报告限定值缺乏引文。只改问法或引文措辞而语义偏离，仍需要阅读 Agent 核对整句。
