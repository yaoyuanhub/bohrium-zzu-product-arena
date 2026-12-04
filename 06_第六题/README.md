# 写作02｜学术语言润色

**polish-academic-manuscript v1.1.0** 面向中文、英文和中英转换的学术稿件。将 [Skill 入口](SKILL.md)、稿件、任务说明和可用底稿交给能读写文件的 Agent，得到完整可编辑稿、逐句审校记录、术语首现和三向事实核查。脚本使用 Python 3.8+ 标准库，可离线运行。

v1.1.0 增加受控术语消失检查、完整数量表达验证和 required_fields 合同支持，并自动处理相邻中文句译成英文后的句间距。回读仍以实际原件、证据和任务范围为准。

从本目录复跑教学例，先用新路径生成候选，再应用样例给出的编辑决定。

```sh
python -B scripts/prepare.py examples/source.md tutorial-work/candidates.json
python -B scripts/revise.py examples/source.md examples/plan.json tutorial-out
python -B scripts/check_facts.py examples/facts.json tutorial-out/changes.json examples tutorial-out/fact-audit.json
```

[完整教学例](examples/usage.md)随附可校验的 `result.json` 示例。输入格式、实际编辑理由、术语表和命题标注见[计划接口](references/plan.md)。证据关联见[三向事实核查](references/facts.md)，其他交付字段见[输出合同](references/contract.md)。

候选句界、单位、引文和术语告警需要与原件核对。语义、语气、可否更正事实与证据权威性由执行 Agent 判断。Office 原生写回和 PDF／PNG 预览使用运行环境中的相应工具，复杂 JSON Schema 需要额外校验。教学例使用自编材料。

[官方题面](https://play.bohrium.com/challenge/product-arena-02-7051d92d)
