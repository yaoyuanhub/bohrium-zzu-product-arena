# 计划和证据格式

## 从候选片段写回

先运行 `triage.py` 浏览 `claims.json`。候选片段是按共有词、数字和区分度检索出来的，须回材料判断论断是否成立。对译文、同义改写或没有命中的条目，直接在原文查找，再用完整计划补入。

基础计划 `base.json` 填 `draft`、`libraries`、`style`、`bibliography` 和 `sources`。在 `sources` 中把每个文献键与实际属于该版文献的文件绑定。`choices.json` 是审阅决定数组。`unit` 复制自清单，`passage` 按该条候选从 1 起计。`why` 写这段材料实际支持的部分，`quote` 可缩短至精确原句；同句多引可提交多个独立成员。完整多位置计算仍可追加到生成的计划。

```json
[
  {"unit":"使用实际候选 ID","reason":"原稿遗漏了该数值的来源","links":[{"passage":1,"key":"lib/a","why":"该版本结果段报告了此组的测量值","locator":"第 3 页，结果第 2 段"}]},
  {"unit":"另一条实际候选 ID","action":"review","reason":"原文只给均值，未报告下降比例","next_step":"向作者索取分母及对照组数据"}
]
```

```sh
python -B "$S/bind.py" --case /input/case.json --queue /app/work/claims.json --base-plan /app/work/base.json --choices /app/work/choices.json --out /app/work/plan.json
python -B "$S/sync.py" run --case /input/case.json --plan /app/work/plan.json --out /app/output
```

每个决定可通过 `old` 指定分句内的一个唯一短语，也可以用 `new` 写精确措辞。换版、换草稿或来源快照变化必须重建清单。`claim-needs-review` 表示成品里还有高风险语句没有已核引文或处置。`quantity-needs-evidence` 表示在对应证据里没有找到同值同单位，需回表核对并修正文稿或补计算记录。确实无需文献引用的自定方法或图号，可以在 `claim_decisions` 写入最终分句的完整 `text`、`kind`（`author-method` 或 `nonliterature-label`）及具体 `reason`；使用原始数据可选 `case-evidence`，另附可回查的 `proof`。无已核引用时保留原文末条目并报待核。仅当任务确实要求清空该作用域的条目时，在对应文末表配置填写 `remove_all_reason`。

`--case` 指向案例 JSON。计划内的相对路径以 **案例 JSON 所在目录** 为基准。工作区里的抽取件、转录和指定 CSL 可用绝对路径。每个案例单独选择输出目录。全部命令只处理本地文件。运行时需保存原始文件、实际使用的抽取件和计划，以便后续独立复核。

下面展示一个最小的可执行计划结构，实际用例应替换为本案内容。`scripts/example.py` 可生成这组教程输入。

```json
{
  "draft": "draft.md",
  "style": "numeric",
  "libraries": [{"ns": "lib", "file": "items.json"}],
  "sources": {"lib/a": ["extract.txt"]},
  "edits": [{
    "old": "The tutorial counted two visits [9].",
    "new": "The tutorial counted two visits {{cite}}.",
    "location": "第一段第一句",
    "reason": "按已核实的方法段修正旧编号",
    "links": [{
      "key": "lib/a", "basis": "direct", "why": "方法段明确给出观察次数",
      "proof": {"file": "extract.txt", "quote": "counted two visits", "locator": "Methods 第一段"}
    }]
  }],
  "bibliography": {"old": "## References\n\n[9] Old entry."}
}
```

## 各层数据

| 对象 | 需要提供的信息 | 处理原则 |
|---|---|---|
| 稿件 | `draft`、`style`、独立文献表的范围 | 支持 Markdown、纯文本、DOCX、JATS XML 和单文件 TeX。Markdown 或纯文本可用 `append:true` 追加缺失文末表，DOCX 请提供现有独立段落作锚点 |
| 文献 | `libraries` 中每项含 `file`、唯一 `ns`，可指定 `format`、`encoding` | 每条记录保留原文件、序号、原主键、散列和字段来源。未被引用的条目保留在登记册 |
| 重复 | `merges` 每项含 `keep`、`other`、`reason:"same-work"`、`proof` | DOI 相同且可比字段相容时自动归并。不同 DOI 或有冲突的卷页不合并。确证为平行著录且只有题名、作者译写或刊名译写不同时，可填写 `bilingual_identity` 说明和出处 |
| 不同报告 | `relations` 同样含 `keep`、`other`、`reason`、`proof` | 用 `preprint-final`、`supplement` 等记录关系。逐引文换版可另填 `previous_key`、`version_reason`，重新登记所选记录的证据。共用汇编文件时，在证据中填 `report_key` 并写明报告、页码 |
| 字段纠正 | `corrections` 每项含 `key`、`field`、`before`、`after`、`proof` | 用出版社题头、原文署名、目录或数据库原记录支持具体字段。原值不符时报待核。资料没有给出的字段留空 |
| 引用点 | `old`、`new`、`location`、`reason`、`links`，可加 `claim`、`scope`、`prefix`、`suffix`、`occurrence` | `occurrence` 从 1 起，先筛前后文再计数。允许一个编辑含多个来源。两处不同的标引位置用两个不重叠的编辑 |
| 每条来源 | `key`、`basis`、`why`、`proof` 或 `proofs` | `direct`、`partial`、`indirect`、`identity-only`。请给部分或间接支持配上范围恰当的正文。反证或缺证不得挂成直接引文，可撤下引文、就近标注，并加 `review` |
| 引用页码 | `link.locator` | 显示给读者，例如 `p. 12`。`proof.locator` 是复核者寻找证据的位置，例如表 2 B 行第 3 列，两者可不同 |
| 文末表 | `bibliography` 或 `bibliographies`，每项含 `old` 或 `append:true`、可选 `scope` 和 `heading` | 缺省作用域为 `main`。每一作用域独立按最终稿位置编号。指定 `heading` 时给最终标题，Markdown 包括 `##` |
| 资料不足 | `review` 中写 `type`、`location`、`claim`、`reason`、`next_step` | 建议用 `contradicted`、`unreported`、`inaccessible`、`uncertain-identity` 区分原文反证、材料未报告、全文不可得及身份不明 |
| 字段映射 | `contract_map` 例如 `{"final_draft":"manuscript"}`；`contract_values` 可包含经核实的嵌套对象 | 映射方向是案例字段到既有输出字段。依据案例校验枚举、文件路径、列表元素和专业含义 |
| 字面符号 | `noncitations` 中写 `text`、`reason` 以及可选前后文 | 例如公式后独立的 `[3]`，只豁免对应出现位置 |

## 表格、派生数值和证据版本

每个 `proof` 至少含 `file`、逐字 `quote` 和 `locator`。可加 `prefix`、`suffix`、`occurrence`、预先取得的 `sha256`。PDF 转录请提供 `original` 和 `original_sha256`，原稿变化会触发复核。字库、连字符或 OCR 造成引文无法精确匹配时，修复转录并回原页确认，记录原始页码、图表标题和看到了什么。

矩形表格可使用 `table`。逐字引语应覆盖表头、目标行及相关脚注。解析器检查纵横交点，支持管道、制表符和成组空格。合并表头或跨页表需保存原始页和可复查的人工转录，准确解释单位、分母和脚注，无法确定则标记待核。以下是两份证据中的一份及配套计算示意。

```json
{
  "file": "table.txt",
  "quote": "Group | Baseline | Follow-up\nA | 40 | 50\nB | 40 | 52",
  "locator": "表2，A行，随访列，单位为百分比",
  "table": {"row":"A","column":"Follow-up","value":"50"}
}
```

```json
{
  "kind": "percentage-points",
  "operands": [{"proof":0,"value":"40"},{"proof":1,"value":"50"}],
  "result":"10","decimals":2,"claim_text":"增加 10 个百分点"
}
```

将第二段对象放入 `link.calculation`。操作数依次为基线、随访，`proof` 索引从 0 起。相对变化用 `relative-percent`，同一组数会得到 25%。`claim_text` 截取稿件中的完整方向、数值与单位。计算器核对选中的单元格、分母、带符号结果、单位和所给短语；Agent 核对组别、研究设计和统计解释。

## 成品和恢复

对于双栏 PDF 中并排的表，安装了 PyMuPDF 时，可用 `python -B scripts/pdf_table.py original.pdf --page 5 --x 左界,列界,右界 --y 上界,行界,下界 --out 工作目录`。坐标是从页左上起算的 PDF 点，边界要覆盖表头和行名。打开 `table.png` 和原页确认范围、标题、单位和脚注。以 `table.txt` 作为逐字证据，把 `cells.json` 的路径放在 `proof.geometry`，同时给出 `original` 和 `original_sha256`。账本将保留页号、单元格坐标和底层词块。

合同另外要求的真实附件用 `artifacts` 声明。每项含已有文件 `file`、单层输出文件名 `name` 和交付理由 `reason`。需要状态枚举映射时，`status_values` 可提供 `complete`、`partial` 对应的案例取值。遇到严格限制额外字段的 JSON Schema，最终 JSON 只投影指定字段，完整状态和证据保存在账本。

旧引文定位失败时，可编辑文本会在能够确认的原编号位置显示“原稿编号 … 待核”，并在 `unresolved-references.md` 保留旧文末表和失败上下文。验证摘要的 `open_issues` 和 `issue_types` 给出未结事项。`ready_for_delivery` 只有在验证通过且无待核事项时为真。

`result.json` 指向可编辑修订稿、`references.md`、`library.json`、`changes.diff` 和 `ledger.json`。后者含原始与最终位置、关键记录的证据、重复候选、合并或关联依据、未决项和输入输出散列。脚本从磁盘重读可编辑稿，核对编号到文末目标、目标到引用和证据原句。阅读大账本时可按 `scope`、`location`、`canonical` 筛选。复跑须使用同一组输入，修订计划时更新来源定位。多个案例使用独立目录。修订重试只更新本工作流在目录中登记的文件，保留无关文件。

