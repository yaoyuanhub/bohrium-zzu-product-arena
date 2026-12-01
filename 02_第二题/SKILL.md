---
name: paper-translation
description: Translate scientific papers or selected passages into source-linked bilingual text. Use for long-document translation, glossary consistency, aligned captions/tables, or checking a draft against the original, including numbers, equations, citations and the scope of scientific claims.
---

# 科研文献翻译与逐段核验

交付读者能逐段回看的译文。先确定语向、指定页段、交付形式、术语约定，再打开原始材料。案例只要求核验或局部重译时，保留已有译文并给出对应段的修订和理由。说明先读本页，最小可复现调用见 [示例](examples/README.md)。

## 1. 确定这次要译什么

在比赛环境读取 `/input/case.json`、实际的 `task.md` 和它们引用的材料。记下真实 `case_id`、任务范围、交付路径及 `output_contract` 的字段名、类型、嵌套和枚举。按题目说明读取 `environment/resources.yaml`（若可见）和其中声明的相对路径，在 `/app/work` 工作。通用调用可以直接提供材料、目标语言、范围和可选术语表。若语向未指定，结合任务说明及原文判断并写明所用语向；已有双语片段只处理任务指定部分。

## 2. 先建原文清单，再写译文

随包脚本由作品作者编写，运行需 Python 3.8+ 标准库。输入为 UTF-8 TXT、Markdown 或带文本层的 PDF。PDF 优先调用环境中可执行的 `pdftotext`。若该命令不可用或调用失败，可回退到已安装的 PyMuPDF（支持 `get_text(sort=True)` 的版本，例如 1.19.1+）。清单中的 `extraction_method` 记录实际读取方式。以下命令适用于官方安装路径；本地使用时将脚本路径改为此 Skill 实际所在目录。

```sh
python3 /skills/weekly-skill/scripts/read_source.py <实际材料路径> /app/work/source.json
```

- 读取器按原文行和实际分页生成 `blocks`，每项含 `id`、`anchor` 和 `source`。普通文本以行号定位，PDF 另含从 1 开始的物理页码；如论文印刷页码不同可补记。PDF 可用 `--first N --last M` 选页。脚本给出的是初步切段，先对照原页读序、题目范围及首尾句，再固定清单。
- 双栏先检查左右栏接续，图表可用 `--layout` 辅助查看。跨页接续时保留两个位置和原锚点，核实后合并成一个逻辑段，或保留两段并注明续接关系。仅在跨行断字符合原页和术语时恢复连字符。同一章节的同名表头按表号和列区分。目标范围含标题、脚注、题注、表头和公式时分别入表。删去重复页眉、排版分隔线或参考文献正文须符合任务范围，并记录理由；正文中的引文编号照录。
- 表格保持行名、列名、数值的对应关系；公式保留源表达式和编号，翻译周围的定义与适用条件。来源可补“图 2(b) 题注”“表 1 第 3 行 B 列”或小节标题及原文首句。定位须能在原材料中复查。
- 资料已按段提供、Office 材料或需 OCR 时，可直接按同一结构建立清单。扫描页优先读取真实页图，用运行环境已有的 OCR 生成候选，再目视核实负号、上下标、希腊字母、单位和栏序。空白提取仅表示文字层不可用。无法读取的位置写入 `warnings`，记录页、区域和原因。已能辨认的片段照实保留；整份不可读取时可交付空清单、来源说明和受限状态。

## 3. 锁定术语并按逻辑段翻译

用文中明确定义优先判定词义，再参考方法、题注和相邻段。建立小型术语表，条目用 `source`、`target`，可加 `aliases`（允许的目标译法）、`case_sensitive`、`ids`（仅适用的原文段号）。对同一段比较的实验组、对照组或设备，给每个有明确定量值的对象加 `bind_quantity: true`。若原译文中均能分成“单个对象＋单个数值单位”的分句，脚本会按对象检查是否调换。可另记 `evidence`（首现位置与依据）。同词不同义时分条并限定段号；英语来源有词形变体时另列实际出现的拼写。首次定义给出全称与缩写，更新译名后回查标题、正文、图表和结论。

让 Agent 生成译文，保存为 JSON 数组，每条含同一 `id` 和 `text`。必要时用 `note` 说明核心译法或歧义。默认状态 `translated`，只能完成一部分用 `partial` 并给出已译文字和原因，无法辨认用 `unreadable`、空译文及原因。长文每批围绕一个小节，携带已定术语、相邻一段上下文和上一批末句。上下文不重复计入译文。保留原句边界，拆句或合句可能引起歧义时，在译注中写明原句起止短语。

每批先交付已完成段，再核对四项语义：**谁或什么、在哪些条件下、发生了什么、能支持多强的结论**。例如 “did not detect an increase” 可译为“未检测到增加”，避免把检测能力写成“确定没有增加”。逐项复查比较组与基线、代词和符号指代、否定和限定的作用范围、相关或因果、让步与例外。多组数据逐组对齐条件—数值—单位；对并列长句、代词或跨句指代，需按句追溯组别，保留各自的量和值。对确有疑义的译法保留原短语和备选解释。

### 逐句复核术语

核验器按原译文句序和每句词项次数配对。遇到同段混用译名会指出段号、原句和对应译句。同句重复时列出的 occurrence 是按计数推定的待查位置。作者可许可的别名放入术语表 aliases。拆并句导致句数不等时，重复术语会提示 term_alignment 并列出候选原句与译句。句号缩写和复杂引文仍需人工核对。

有上下文依据的合译、省略或换序可在对应译文行加 term_links 数组。每条含 term、source_sentence、occurrence、target_sentence（均从 1 计数）、kind（merge、ellipsis 或 reorder）、quote（在该译句唯一出现的确切片段）和 reason（语义理由）。对于句数变化的重复词，逐一标明各次出现的去向。merge 与 reorder 的 quote 必须精确圈定一个约定译名或允许别名；ellipsis 可圈定代词、并列谓语等承担原义的译文。审核人应对照原文决定理由是否成立。有据决策写入 audit.json 的 term_alignment_notes；无效链接继续报错。

## 4. 核验、定点返修和交付

```sh
python3 /skills/weekly-skill/scripts/review.py /app/work/source.json /app/work/translations.json --glossary /app/work/glossary.json --out /app/work/review
```

术语表可省略。运行得到 `audit.json` 和按原文顺序排列的 `bilingual.md`。核验点包括标识、覆盖、术语、数字、常见数值单位组合、方括号数字引用、可识别的图表式号和 LaTeX 定界公式。英译中还会对否定证据、不能排除、必要条件和相关性表达给出语义提示。提示只表示需要核对整句，合格的意译也可能被标出。对差异按段号回原页，修正后重新核验，记录实际改动。有明确依据的写法差异（如单位换算或编号风格）保留依据和原始检查记录。出现 `requires_review=true` 时复查报告、抽取警告和部分译段。脚本只检查显式标记；复杂句中的实际词义、隐含组别、符号对象、论证关系、复杂单位、图片公式和作者年份引用仍需 Agent 对照。若工具不可用，以同一原文清单逐段核验，并在结果中注明方法。

比赛中按实际案例要求将最终译文、术语、证据、真实状态、不确定项及改动映射到原始 `output_contract`，写出 `/app/output/result.json`，保留全部规定字段和原始 `case_id`。若使用单独对照或术语文件，将实际产物放到 `/app/output`，结果中仅引用已落盘的文件。以案例要求决定 Markdown、表格、Office 等格式；可编辑 Office、幻灯片或图示另存真实 PDF/PNG 预览。最后重读结果 JSON，逐字段对照约定并检查引用可打开。时间有限时优先保存已有结果、范围和待处理位置。平台记录实际运行与对照数据。
