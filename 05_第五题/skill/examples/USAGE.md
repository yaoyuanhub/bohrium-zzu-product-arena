# 虚构双篇示例

从 Skill 解压根目录运行。论文、样本和数值均为教学用虚构材料。

```sh
python -X utf8 -B scripts/graph_tool.py check-result --case examples/input/case.json --initialize output --output work/initial-validation.json
python -X utf8 -B scripts/graph_tool.py index --input-dir examples/input --output work/material-index.json
python -X utf8 -B scripts/graph_tool.py build --candidate examples/draft.json --index work/material-index.json --case examples/input/case.json --output-dir work/attempt
python -X utf8 -B scripts/graph_tool.py check-result --case examples/input/case.json --result work/attempt/result.json --graph work/attempt/graph.json --queries work/attempt/query-results.json --validation work/attempt/validation.json --output work/attempt/final-validation.json --publish-to output
python -X utf8 -B scripts/graph_tool.py check-result --case examples/input/case.json --replay output
```

两个独立论文共四段。预期 Method A 查询命中 0.81，Baseline B 命中 0.73，跨篇样本明确分离。肯定直接对照查询为空，Sample X 的邻居查询返回两个歧义候选。根结果、图谱、答复、GraphML 和校验报告可以由相同结果哈希交叉定位。
