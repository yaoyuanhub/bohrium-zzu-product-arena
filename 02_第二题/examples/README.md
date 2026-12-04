# 离线示例

这个合成的遥测材料和示意译文用于回放工作流。在解压后的 paper-translation 目录运行。Python 3.8+，本示例仅需标准库；work 和 out 初次运行应为空目录或尚不存在。

```sh
python -S scripts/read_source.py examples/source.txt work/inventory.json
python -S scripts/workflow.py --work work --output out start --case examples/case.json --inventory work/inventory.json --glossary examples/glossary.json
python -S scripts/workflow.py --work work --output out next --size 2
python -S scripts/workflow.py --work work --output out apply examples/translations.json
python -S scripts/workflow.py --work work --output out finish --confirmed
```

打开 out/result.json 查看状态 complete 和三个已对齐译段，打开 work/bilingual.md 查看对照，打开 work/audit.json 查看词表出现次数与核验结果。把示意译文中参考通道和试验通道的 10 ms、12 ms 对调，再用独立的 review.py 检查，结果会指向对应段的量值归属。论文翻译时由 Agent 根据原件生成译文；本例回放存好的示意译文。
