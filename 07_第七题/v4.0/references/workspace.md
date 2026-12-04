# 原始案例入口

先读 case.json 和 task.md，决定目标是修改稿件、从材料撰写新稿，还是只转换书目。命令中 `S` 表示本 Skill 的 scripts 目录，`W` 表示该案例的独立工作目录。

```sh
python -B "$S/paperflow.py" prepare --case /input/case.json --work "$W"
python -B "$S/paperflow.py" search --case /input/case.json --work "$W" --query "英文对象名 指标 研究条件" --limit 6
python -B "$S/paperflow.py" finish --case /input/case.json --work "$W" --out /app/output
```

**准备。** 无法唯一选择稿件时用 `--draft` 指定输入根目录的相对路径。可传 `--mode edit`、`--mode catalog`、`--style apa7`、多次 `--source`、或 `--aliases`（术语到检索同义词的 JSON 对象）。重做准备时换一个工作目录。`review.md` 给出记录、来源、章节和所有待审阅分句。`session.json` 有稳定 ID、原始位置和前后文。`cards.json` 有全文候选证据和坐标，`evidence/` 有提取文本与可识别的矩形表。标题确认可自动绑定原文和记录。候选不唯一、DOCX/JATS/LaTeX 的复杂范围、多个文末表或特殊合同字段，在生成的 `plan-base.json` 中确认。只给 PDF 而要求生成新稿时，先依任务编写可编辑草稿，然后用 `--draft` 指定它的绝对路径。

**审阅。** 打开每个指定原件，尤其核查标题、单位、比较对象和表注。勾选的片段可以从任意卡中选，检索位次仅用于导航。没有命中时用原文语言改写查询、读原页或按 `plan.md` 使用自建转录。页图、扫描页和复杂跨页/跨栏表需视觉确认。书面证据应缩短到足以判断的范围，用 `quote` 选择原文的逐字子串，`must_contain` 可要求某些条件出现于选定证据内。不要用关键词命中代替语义判断。

把审阅结果写入 `decisions.json`。以下为结构示意，ID 和文件名须使用本案生成的值。

**扫描页和图内数字。** 打开 PDF 原页，确认图例、方向、刻度和统计单位，再按左上原点的 PDF 点坐标框选区域。用 `python -B "$S/paperflow.py" transcribe --case /input/case.json --work "$W" --source paper.pdf --page 3 --box 40 80 360 210 --text "逐字照录的图内文字"` 生成视觉核查卡和原页裁图。检查返回的 PNG，决定是否引入该卡。仅有图形或刻度时，不把估读值作为论文报告的精确数值。成功引用的裁图、转录和原 PDF 指纹都能从交付物回查；手工转录的语义与精度由审阅者负责。

```json
{
  "bindings": {"source.pdf": "lib1/paper"},
  "items": [
    {"unit":"u1","action":"cite","new":"核准后的分句{{cite}}。","reason":"原文明确了适用条件",
     "links":[{"record":"lib1/paper","why":"该实验在这一组条件下测得此值",
               "evidence":[{"card":"实际卡ID","quote":"所选片段中的原文","must_contain":["原文中的实验条件"]}]}]},
    {"unit":"u2","action":"uncertain","reason":"材料只给出了样本量，没有报告此结局","next_step":"索取原始结局数据"},
    {"unit":"u3","action":"keep","reason":"段落过渡，未引入外部事实"}
  ]
}
```

- 同句群引的每个 `links` 成员单独写 `why` 和 `evidence`。同一分句中不同事实需要各自标引时，用同一 `unit` 下两个不重叠的 `old` 子串和各自的 `new`。一次覆盖多句时逐句检查支持范围。
- 原始来源绑定文件以 `session.json` 中的 `source` 为键。未确认的同名记录留待核，不能为了通过校验任意绑定。多报告汇编可改用传统计划指定细粒度转录和报告 ID。
- 矩形表卡可以选 `{"card":"表卡ID","cell":["行名","列名"]}`。脚本从对应交点抄取实际数值并绑定格子几何位置。给同一来源传入两个单元格和 `calculation` 可复算差值。单位或分母只见于表注时，把表注卡也放入该成员的证据组。
- 对自行制定的方法或普通编号，用 `keep`、`kind:"author-method"` 或 `"nonliterature-label"` 及具体理由。保留事实但证据明显相反，可用 `contradicted` 并说明冲突与下一步。如能据原文更正，直接 `cite` 并给出更正后的句子。仅编辑文字用 `edit` 和 `new`。
- `finish` 可在部分分句完成时运行，已完成的稿件会写出；未审分句按位置列为待核。排版规范、`csl` 文件、文末表作用域、`merges`、`relations`、`corrections`、附加交付物及 `contract_map` 都可以在 `plan-base.json` 里补充。输入文件变化后重建工作目录。

**同值错配。** 一段话同时出现多个对象时，先选择能独立支持论断的原文子串。在文字证据上可附 `"same_clause":["Control","24"]`，要求这两个原文词在同一子句内。该检查按词和数字匹配，语义、指标定义与否定关系仍需读原件。矩形表格的 `cell` 可配 `"unit":"%"`，程序在所选格、行列标题或绑定表题中核对，其他单元的同值不能替代该格。

**纯书目。** `prepare --mode catalog` 后复核记录关系与样式，直接 `finish` 即可得到规范化文末表、CSL JSON、RIS、BibTeX 及变动/字段来源账本。RIS 和 BibTeX 会重新读取并对照标识、题名、作者与编者顺序、年份及关键卷页。仅含年份的交换输出使用 CSL JSON 保留完整日期。BibTeX 键中的空白等特殊字符进行百分号编码，回读时还原。

**可复现的最小示例。** `python -B "$S/example.py" /app/work/tutorial-v3 --workflow` 会在一个新目录下生成示例输入、执行准备、填写该教学案例的审阅决定并交付成品。打开其 `output/revised.md` 查看原来的 [9] 如何变成 [1]，打开 `output/author-review.md` 查看与原始句子的联系。运行中的原件始终保留；选用的工作区证据转录随结果一并保存，可在只保留输入与输出时复核。
