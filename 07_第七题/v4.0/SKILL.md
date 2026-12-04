---
name: citation-sync
description: 根据真实稿件、文献导出与原始证据，完成引用定位、编号重排、文末表同步、去重、格式转换和逐论断来源核验。用于跨章节、图表注、附录、不同论文版本和原生可编辑稿件。Produces an editable manuscript and a verifiable claim-to-source ledger.
---

# 参考文献与引用管理

从本案材料生成作者可以继续编辑的稿件与书目。版本 4.0，核心运行环境为 Python 3.10+。

## 默认入口

读完 `case.json` 和 `task.md`，先运行 `paperflow.py prepare`。它从原始文件发现文献库、提取全文和表格、关联来源、生成基础计划，并按稿件顺序列出每个分句。读 `review.md`，用 `search` 随时查原文，为分句填写 `decisions.json`，再用 `finish` 输出可编辑稿、独立书目、作者核对报告和机器账本。纯书目任务选 `--mode catalog`。完整调用和决策格式见 [原始案例入口](references/workspace.md)。

```sh
S=/skills/weekly-skill/scripts
W=/app/work/citation
python -B "$S/paperflow.py" prepare --case /input/case.json --work "$W"
# 阅读原件、确认绑定、填写 $W/decisions.json 与案例特有的输出字段
python -B "$S/paperflow.py" finish --case /input/case.json --work "$W" --out /app/output
```

先判断本案需要机械重排、依作者指示落引，还是核实论断。依作者指示可以定位条目；要声称科学结论得到支持，须逐篇读到相应结果。读 [字段、落点与旧号操作](references/field-workflow.md)，按需使用 `field_decisions`、`placements`、同记录字段查询和旧号映射。作者请求保留缺证结论时，就近说明缺少什么。交付前核读 `author-review.md`，从书目回查来源字段，从句子回查原件、对象、比较组和限定条件。

## 单独调用底层工具

遇到同值不同组、图表内数据、版本混淆、可疑 DOI 或混合书目时，按[难例处理与方法来源](references/methods.md)核对。任务给定原件范围时使用本地检索；如允许外部目录，参考该页的回执与 DOI 查询用法。最小整流程示例可运行 `python -B "$S/example.py" /app/work/tutorial-v3 --workflow`。

1. 读取 `/input/case.json` 全文和同目录 `task.md`。记下原始 `case_id`、材料范围、受众、体裁、目标文件、引用规范及其版本、编号作用域、允许改动的内容和 `output_contract`。遇到字段名称或结构不同，以原案例为准。
2. 脚本相对本 Skill 所在目录。官方安装路径为 `/skills/weekly-skill`。先运行以下命令，并打开输出的 `inventory.json` 及其中指向的原件。PDF 的页边界保留在抽取文本的换页符中。复杂表格、断栏、图注、上下标和 OCR 数字须回原页核对。
3. 找到可编辑底稿后保存第一份真实进度。工作计划及抽取文本放 `/app/work`。先完成证据充分的章节，再扩大范围。给文件写回、复核和必要的 Office 渲染留出时间。

```sh
S=/skills/weekly-skill/scripts
python -B "$S/sync.py" inspect --case /input/case.json --work /app/work
python -B "$S/sync.py" checkpoint --case /input/case.json --draft "实际稿件相对路径" --out /app/output
python -B "$S/library.py" "/input/实际文献库" --ns lib
```

若输入为 PDF 稿件或没有可编辑底稿，按任务约定生成可编辑转录，记录原件散列、页码、段落及人工复核位置，用转录路径作为 `draft`。修订 DOCX 优先保留原件结构。多文件 TeX 工程需保留主文件、被引用章节、图片和构建配置，逐个处理受影响文件，再在同一工程编译。

## 建立可核对的编辑计划

先确定本案真正要交的文件。例如只要求规范化书目或修订引用表时，优先按原字段顺序写出这份文件，逐条附原记录键、去重决定和缺失字段。材料只有论文且任务要求撰写新稿时，先根据原论文写出有实际内容的草稿，再给事实加引文。一般性的引文检查流程应服务于案例明确指定的产物。

有稿件时先从正文、图注和附录找遗漏。对 Markdown、纯文本或 DOCX，下面的命令会列出原稿中带数值、引文或实证表述的候选分句，以及最多三段可能相关的文字。可以重复传入 `--source`，PDF 使用上一步产生的抽取文本。未标引且没有检索命中的分句同样保留。回原页核对候选片段的对象、指标、数值和单位。普通无数值论断和特殊文体仍需通读。

```sh
python -B "$S/triage.py" --case /input/case.json --draft "稿件的相对路径" --source "来源文字的路径" --out /app/work/claims.json
```

对于能定位到候选片段的条目，可使用 `scripts/bind.py` 从审阅决定生成正式计划，避免重复誊写稿件、引语和位置。示例和命令见 `references/plan.md` 的“从候选片段写回”。多层表头、复杂群引或需要计算的项目使用完整计划格式。即使跳过候选检索，正常运行也会在最终文本或 DOCX 中复查可能遗漏的论断。

- 盘点标题、正文每句话、表格单元、图注、脚注、脚注定义、附录和全部旧文末条目。分清文献编号、公式号、图号、样本编号和普通链接。记录删除、调序、新增引文和原本无标引的事实。先确定章节最终顺序。同一句含两个不同来源的分句，给每个分句独立的引用位置。一篇文献支持多句话时明确支持范围。
- 导入实际文献库并使用 `命名空间/原记录键`。识别不同数据库导出、中文/英文平行题名和机构署名。先核对报告身份，再核对论断。预印本、期刊版、会议版、勘误、附录各自保留记录。需要优先正式版时，逐个论断打开新版证据，分别决定替换、保留旧版或标注待核。
- 每个论断写清对象、比较组、指标、单位、时间窗、方向、统计限定和来源贡献。一个群引中每篇文献都要回答它支持哪一部分。表头、行、脚注共同决定一项数值时，引用到同一版本的实际单元格，必要时保留多段证据。不得用 DOI 解析成功、摘要主题一致或题名相似代替原文支持。
- 使用 `references/plan.md` 的字段在 `/app/work/plan.json` 写出具体计划。`old` 从实际底稿截取，输入重复时加前后文或出现次序。`new` 是交付给作者的最终文字，`{{cite}}` 放在需要支持的分句位置。删引、改写或加待核说明可以没有占位符。来源不足、仅间接支持、资料冲突要给出明确理由和下一步。禁止基于未读全文补造引语、页码或元数据。
- 文末边界逐个登记。`scope` 表示案例指定的独立文献表。全稿统一编号时，图注、附录和脚注复用主表。LaTeX 的 `refsegment` 默认与其 `refsection` 共享编号，只有案例或排版配置明确分表才拆作用域。

## 运行并复核成品

```sh
python -B "$S/sync.py" run --case /input/case.json --plan /app/work/plan.json --out /app/output
python -B "$S/sync.py" verify --case /input/case.json --out /app/output
```

1. 打开 `result.json`、成品稿、文末表和 `ledger.json`。从最终编号反查文末记录、原导出条目、证据原句及其位置。再从每条文末记录回查正文。逐条处理 `edit-withheld`、`unmapped-marker-candidate`、DOI 冲突、未识别样式和人工确认项。只有确认为公式、数组等的编号才加入 `noncitations` 并注明依据。
2. 对照原任务逐字段检查 `output_contract`。用 `contract_map` 填充同义字段，用 `contract_values` 提供案例真正需要的嵌套结构或实际产物路径。按需补充可编辑的指定文件，再从磁盘复核它们。脚本无法判断的合同条款需要 Agent 核读。自定义最终交付须同步审计文件并再次校验。
3. 对 DOCX 打开实际 PDF 预览，查正文、表内、跨页、上标和 Word 域错误。遇到活动 Zotero/EndNote 域、修订、超链接等复杂结构，默认保留原结构并记录具体段落。若有可用原生编辑器，在副本中更新域并复核。原生预览不可用时明确记录缺口。JATS 查 `xref@rid` 和唯一 `ref@id`；LaTeX 查 `cite` 和 `bibitem` 或同步的 `.bib`，按案例工具链编译检查。
4. `complete` 表示当前检查没有未结事项，`partial` 附可用稿及剩余问题，`failed` 附运行失败原因。进程返回 0 可以同时有 `partial` 和人工待核项。`verify` 的 `verified` 表示记录与磁盘成品和来源相符。对论断是否蕴含、全部格式细则及版面质量仍须阅读原文和成品。在时限内优先修正涉及数字、错引版本或整段编号漂移的问题。

## 独立演示

以下命令会在一个新目录创建合成练习、真实运行格式的计划和简单的出处摘录，便于复现接口。

```sh
python -B "$S/example.py" /app/work/cite-demo
python -B "$S/sync.py" run --case /app/work/cite-demo/input/case.json --plan /app/work/cite-demo/plan.json --out /app/work/cite-demo/out
python -B "$S/sync.py" verify --case /app/work/cite-demo/input/case.json --out /app/work/cite-demo/out
```

示意结果为 `The tutorial counted two visits [1].`，文末同一条记录编号为 `[1]`。`citation_map` 给出 Methods 原句和字符区间。完整的字段约定见 `references/plan.md`，格式、依赖和异常范围见 `references/formats.md`。
