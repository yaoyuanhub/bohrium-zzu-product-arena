# 离线示例

合成遥测材料，batch.json 保存示意译文。解压至干净目录后，在 paper-translation 下运行。需要 Python 3.8+。

```sh
python -S scripts/workflow.py --work work --output out start --case examples/case.json --glossary examples/glossary.tsv
python -S scripts/read_source.py examples/source.txt work/draft.json
python -S scripts/workflow.py --work work --output out freeze work/draft.json
python -S scripts/workflow.py --work work --output out next --size 2 --word-budget 550
python -S scripts/workflow.py --work work --output out apply examples/batch.json
python -S scripts/workflow.py --work work --output out finish --confirmed
```

out/result.json 应为 complete，含三个译段。work/translation.jsonl 与 work/qa_report.json 分别保存译段台账、术语证据、覆盖和指纹。草稿示例的默认角色为 body；实际任务先按原页核定位置和角色。实际译文由 Agent 生成。

单次独立核验：

```sh
python -S scripts/review.py work/source_segments.jsonl work/translation.jsonl --glossary work/glossary.tsv --out qa --strict

python -S scripts/audit_translation.py --source work/source_segments.jsonl --translation work/translation.jsonl --glossary work/glossary.tsv --report qa/standalone.json --render qa/standalone.md --strict
```
