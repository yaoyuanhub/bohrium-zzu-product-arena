# 写作09｜方法与实验章节写作

工具演示使用随包的 JSON 表格资源。从 Skill 根目录执行 `python3 examples/prepare_tables.py /app/work/q09-demo`，将示意数据写入新的工作目录。下文命令使用该目录；本地调用时可换成自己的可写路径。生产案例直接读取案例原件。

**traceable-methods v1.4.2** 根据实验原件撰写或修订可编辑的方法与实验章节。Agent 按目标图表核实生成运行、有效参数、分析集和比较条件，并保留关键事实的原件位置及作者待确认项。

## 调用

加载本目录的 [SKILL.md](SKILL.md)，向 Agent 提供案例的 case.json、task.md 和实验原件，指定输出目录。完整输入、调用方式、中英示意稿和结构化结果见[写作示例](examples/writing/README.md)。包内核查工具使用 Python 3.8 及以上版本的标准库。

若主实验与先导实验恰有相同读数，可在本目录运行下面的示例，核对图表的运行号是否与原始观测一致。报告会分别列出冲突与需要回查的材料。[运行归属规则](references/attribution.md)

```sh
python3 scripts/evidence.py audit /app/work/q09-demo/input /app/work/q09-demo/attribution.json /app/work/q09-demo/attribution.md
```
