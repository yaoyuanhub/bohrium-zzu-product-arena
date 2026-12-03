# 端到端使用示例

这是一个虚构的接口示例。科研事实、正文和交付状态仅用于展示调用方式。示例任务是根据补表脚注与运行记录修订论文第 2.3 节，并同步英文段落。

在已加载本 Skill 的 Agent 中输入：

> 使用 traceable-methods 读取 examples/writing/input/case.json、同目录 task.md 及两份原稿和记录。按该例契约完成改稿，将文件写到当前运行独立的输出目录。

平时从 Skill 根目录调用工具，命令中的 `OUT` 换为此次运行的输出目录；Python 使用现有解释器即可。第一条查看案例契约，第二条检查本次运行交付的 JSON 与稿件路径。

```text
python scripts/contract.py inspect examples/writing/input/case.json
python scripts/contract.py check examples/writing/input/case.json OUT/result.json --output-root OUT --artifact /manuscript/path
```

[输入原稿](input/draft.md)与[实验归档](input/records.md)构成此例的全部研究材料。[示意稿](example-output/section.md)和[示意结构化结果](example-output/result.json)展示修改范围、证据写法和作者待办。检查示意文件本身时，将上述命令中的 `OUT` 换为 `examples/writing/example-output`。

复核两处：脚注 b 只改变定位误差的分析集，两种语言均须保留检出率的原分母。E42 复用 P07，R18 的启动记录无法确定 P07 的模型来源；现有材料足以完成改稿，输出状态按此例定义取 `needs_author`。
