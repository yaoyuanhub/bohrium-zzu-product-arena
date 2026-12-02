# 一次最小调用

以下演示使用自拟材料。从 Skill 根目录运行，Python 3.8+，无需安装依赖。

```sh
python scripts/source_index.py build run/index.json examples/paper.md
python scripts/source_index.py find run/index.json "中位数"
python scripts/note_audit.py ledger run/index.json examples/ledger.json run/audit.json --markdown run/notes.md --views run/views.json
```

将 paper.md 换成自己的论文，Agent 就需要从实际原文建立新 ledger。上例预期形成两项带出处的笔记；第二项关联原文第 9 行，并可从“median”返回。audit.json 应记录 3 条通过匹配的短引。论文卡记录两种环境下的中位数，待核项记录离散性，便于下次索取原始读数。此为示例输出，不是组织方案例。对受案例契约约束的运行，另按 SKILL.md 生成并检查 result.json。
