# 阅读15｜文献知识图谱构建

郑州大学分站赛第五题的独立 v1。阅读 Agent 从两篇论文提取带原句定位的有向关系。标准库工具核验引文和身份、生成查询子图，并独立校验输出合同和回放证据。

- [Skill 入口](skill/SKILL.md)
- [运行教学示例](skill/examples/USAGE.md)
- [输入与查询协议](skill/references/protocol.md)

需要 Python 3.9 或更高版本。进入 `skill` 目录运行示例，依次执行 index、build 和 check-result。教学论文中的同名 Sample X 对应两个样本，Method A 和 Baseline B 各自查询返回对应读数。正式运行从实际任务和论文重新抽取实体、关系和答复。零命中、归属冲突、缺篇及未报告项在各自的查询和图谱证据中保留。
