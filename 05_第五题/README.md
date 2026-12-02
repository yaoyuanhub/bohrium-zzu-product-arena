# 阅读15｜文献知识图谱构建

**版本 1.1** · 郑州大学分站赛第五题。给阅读 Agent 两篇科研论文，输出可查询图谱。每个实体和断言保留论文标识、段落号、逐字短引与原文件定位；合并的方法概念仍可回到两篇各自的观测结果。[Skill 入口](skill/SKILL.md) · [输入与查询协议](skill/references/protocol.md)

## 运行最小示例

需要 Python 3.9 或更高版本。进入本题的 skill 目录，依次执行以下命令。

```sh
python scripts/sources.py index examples examples/mapping.json demo/index.json
python scripts/graph.py demo/index.json examples/annotations.json demo/graph.json
python scripts/query.py demo/graph.json examples/questions.json demo/queries.json
python scripts/caseio.py assemble examples/case.json demo/result.json --template examples/result-layout.json
python scripts/caseio.py check examples/case.json demo/result.json
```

示例收录两篇教学用短文，共五段；输出包含四个规范实体、四条有向断言、四项已执行查询，其中一个问题缺少比较证据。详见[示例输入与预期结果](skill/examples/USAGE.md)。

## 用于新论文

Agent 根据新任务读取原文并生成抽取记录，程序执行证据核对、构图与查询。对于共享指标下的同篇多组结果，数值节点需要有直接指向它的实验方法或对象。跨篇实例合并须具备双方原文支持的同一持久标识和版本。普通 XML 缺少原生段号时可启用绝对 XPath 回查。

在两篇开放许可的引文归一化论文上，本地运行得到 17 个节点、18 条断言、5 项对齐决定及 8 项已执行查询。一项关于同样本直接对照的问题返回空结果。两篇论文的适用范围和比较条件可从原文核查。[Radicchi 与 Castellano，2012](https://doi.org/10.1371/journal.pone.0033833) · [Chatterjee 等，2016](https://doi.org/10.1371/journal.pone.0146762)

维护时先重放教学示例，再检查引文位置、方法与读数的归属、缺证据问题及身份不明的实例。图谱中每条短引可由代码回查；原句是否支持科研解释需要阅读者判读。
