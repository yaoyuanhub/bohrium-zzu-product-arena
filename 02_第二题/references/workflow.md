# 操作与记录格式

## 冻结原件

read_source.py 支持 UTF-8 TXT/Markdown 与 PDF。--first、--last 是包含两端的物理页或文本行号。--layout 提取 PDF 布局。PDF 优先调用 pdftotext，失败可用 PyMuPDF。脚本输出待核定的 JSON 草稿。对照原页核对首末页、跨页跨栏、表格、脚注和公式，按任务拆出独立单元。OCR 缺失时仍可从清晰原图核定，无法读出的单元保留原位及 source_issue。

PDF 草稿记录 pdf_page_count、extracted_page_count 和 page_checks。pdf_page_count 为空时以 PDF 查看器核对实际总页数。page_checks 标记空页、低文字量、异常字符和可能的栏序或表格问题。按指定范围核对提取页数，再检查标记页和首末页的渲染图。图内公式、题注和表格仍回原页逐项确认。

正式的 source_segments.jsonl 每行含 segment_id、逐字 source、source_location，另可给 protected、source_issue。例：

```json
{"segment_id":"p2-body-3","source":"The detector was\ncalibrated before testing.","source_location":{"anchor":"物理页 2 左栏末行至页 3 首行","section":"Methods","role":"body","page_start":2,"page_end":3,"pages":[2,3],"printed_labels":["iv","v"],"page_anchors":[{"page":2,"column":"left","anchor":"末行"},{"page":3,"anchor":"首行"}],"sentence_start":1,"sentence_end":1}}
```

anchor 为可读定位，section 为真实章节或空串，role 取 title、abstract、heading、body、list、caption、figure_caption、table_caption、table_header、table、table_row、formula、equation、footnote、bibliography、reference、page_number。已知端点而省略 pages 时，逐页覆盖采用端点之间的每页；非连续页必须给实际 pages。句子端点以 1 起算；印刷页标与物理页分别记。freeze 或 start --inventory 也可接收旧 JSON 草稿，可为各块补核过的 source_location。--exclusions NOTES 读 JSON 数组，每项给被排除文字的原样 source、source_location 和 reason。排除记录进入改动和 QA。正文与范围内的书目、页码和重复科学陈述各自保留稳定 ID。

## 词表和译段

glossary.tsv 的固定前五列为 term_id、source_term、target_term、source_segment_id、note。附加列 source_aliases、retired_target_terms、aliases、ids 为多值，以竖线分隔，值内不能有竖线。aliases 为允许译名，ids 限定段落作用域，case_sensitive、bind_quantity 为 true、false 或空。用 source_segment_id 指向实际出现词或别名的段。可以导入等价 JSON 数组，source/target 为长字段名的简写。用 glossary TERMS --reason REASON 变更词表，已有概念保留 term_id，旧首选译名自动加入废弃清单。回查使用源词及变体涉及的已译段。

apply 的 JSON 数组项含 id、text、glossary_ids、translation_note。translated 为默认值。partial 保留已有译文并写明缺口。unreadable 留空并写理由。preserved 逐字复制并写照录依据，兼容输入 retained。冻结时预建 untranslated。跨段指代的 antecedent 为另一原文段 ID。用 apply BATCH --reason REASON 修改已有译段，重放同一批次保持内容和修订历史一致。

term_links 支持经原文核对的合并、省略和调序。每项字段为 term（术语 ID、精确原词或别名）、source_sentence、occurrence、target_sentence、kind、quote、reason。序号从 1 起算。kind 为 merge、ellipsis、reorder。quote 为译句中唯一的确切片段，merge 和 reorder 必须覆盖允许译名。merge 时为共享目标的每次出现分别写证据。ellipsis 写可回指的唯一片段和先行词。断句、逐次匹配与原译句证据位于 qa_report.json 的 term_occurrences。

review_notes 可解释 quantity_alignment 或 semantic_signal 的有据语义及排版例外。每条须给 code、分别可唯一定位的 source_quote、target_quote 和 reason。在译注里保存对照组、量值、条件、指代和例外的判断依据。链接缺失、组间量值互换、术语 ID 失配和旧译残留应回原件纠正。属于链接的特殊末尾字符放入 protected。复杂数学、跨句关系及非中英词法结合原件查验。

## 否定归属

semantic_polarity_binding 在原译双方的简单英译中短句都能唯一确定对象与谓词时，核对肯定或否定是否翻转。对象由有据词表的原译名称与别名识别，也支持两侧一致的编号组，例如 Group A 和 A组。规则覆盖响应、观察到效应及检测到信号的常见表达。按对象和谓词配对，叙述顺序可以调整。主语明确、只说明测量或采样流程，或陈述室温、环境温度保持稳定的独立短句可跳过，附近能对齐的实验结论仍检查。错误项保留段号、来源定位、匹配到的对象名、原译短句、谓词与各自极性。回读证据后修改译段并复验。

带跨句代词、重复对象、条件、未对齐谓词、双重否定或间接结论的段落留给人工判读。分别核对“无显著差异”与“没有差异”，以及“未观察到效应”与“证明无效”各自表达的证据强度。原有 semantic_signal 继续提示词法信号变化。

## 恢复、预算和交付

同一案例重复使用同一 --work、--output。start 可在未冻结时保存部分结果，freeze 接收核定清单。用 checkpoint.json 恢复；refresh 重建 source_segments.jsonl、translation.jsonl、glossary.tsv、bilingual.md、qa_report.json、budget.json、contract-check.json。遗留 .writer.lock 只在确认记录的拥有进程退出后清除。QA 全局以原文清单为分母，每个跨页段全局计一次，在各涉及页分别统计。报告按角色另行统计，并记录三份输入的 UTF-8 字节 SHA-256。独立入口为：

```sh
python scripts/review.py INVENTORY TRANSLATIONS --glossary TERMS --out QA --strict
```

独立核验可读 JSON 或 JSONL，指纹按实际输入文件计算。--strict 遇未解决错误返回 1，输入失败返回 2。疑似整段照抄为警告，未处理时阻止工作流标为完成。

全局 --request-count N 放在子命令前，填写可从框架取得的累计请求数，含重试。未知写入 unavailable，last_observed 表示上一次实测。--word-budget 从英语词与东亚文字长度估计批次；超过上限的单段保留 ID，单给一段并提示。budget.json 用单调时钟测量。本轮到 600 秒或 48 请求优先补齐要求，到 820 秒或 64 请求起停止返回新译批，定量核对、渲染、落盘仍可运行。

默认结构为 case_id、status、sections、sources、uncertainties、change_records。段字段为 id、locator、original、translation，已知页时加 pages。按实际合同传 --adapter MAP。例如：

```json
{
  "paths":{"case_id":["meta","case"],"status":["meta","state"],"segments":["items"],"uncertainties":["limits"]},
  "section_fields":{"segment_id":"segment_id","source":"source","target":"target","source_location":"source_location","glossary_ids":"glossary_ids","translation_note":"translation_note"},
  "states":{"partial":"draft","complete":"done","unreadable":"unknown","failed":"error"},
  "base":{"language":"zh-CN"}
}
```

paths 是互不重叠的对象键数组，须映射 case_id、status、segments。其他按实际题面填写。--sources 和 --uncertainties 接收 JSON 数组。--failure-reason 可在 finish 指明观察到的失败，并使用实际允许且已映射的状态。--publish-artifacts 可在 start、refresh 或 finish 选择 source_segments.jsonl、translation.jsonl、glossary.tsv、bilingual.md、qa_report.json。契约允许时可在 start 选择附件，让 freeze 即导出初始台账和词表。首个 result.json 尚不满足 minItems 时，附件依然可读。后续若已有有效结果但当前候选失败，则在工作目录续写并保留已交付的结果及配套附件。在 base 的实际字段引用相对文件名，要求的主正文字段继续填入实际译文。

标准库校验常见 JSON Schema 约束；未覆盖项记录在 manual_checks，当环境提供完整验证器时按原模式核验。文字式契约手工确认。无有效候选时看 WORK/result.candidate.json 和 WORK/contract-check.json，保留最后有效结果。完成态无效时先尝试符合契约的部分候选。finish 的 0 为完成，1 为有缺口，2 为输入或读写失败。

## 独立 JSONL 审计

用 audit_translation.py 检查 UTF-8 JSONL，--report 与 --render 可写入独立目录，--source 与 --glossary 可选。以下是最小定位示例。

~~~json
{"page_start":1,"page_end":2,"section":"Results","role":"body","sentence_range":[1,2]}
~~~

也可给旧式 anchor 与 pages。旧式带 anchor 的文本记录可没有页码或章节名。对齐按整个原始对象比较，报告按输入字节计算 SHA-256。单个连续范围最多覆盖 10,000 页，已知不连续的页用有序 pages 明示。

源记录需要 segment_id、source、source_location。译文记录还需要 target、glossary_ids、translation_note、status，接受 translated、preserved、untranslated、unreadable。预建状态须有原因，照录逐字相同，译注必填。TSV 为 term_id、source_term、target_term、source_segment_id、note 五个必备表头。基本字段中的术语 ID、原词、译法和来源段须非空。source_aliases、aliases、retired_target_terms 和 ids 多值优先使用带左右空格的双竖线，兼容工作流已有单竖线形式。

普通审计在发现可修订问题时也输出两件工件并返回 0。--strict 遇审核错误返回 2。可报告的格式错误始终写报告和可读部分并返回 2。输入无法读、TSV 表头不完整、输出冲突或写入失败返回 1。只传 --translation 时仍检查自含原译文，顺序为 null，每个有效段报 extra_segment。严格模式因此返回 2。

报告 summary 列实际输入记录数、有效段数、全局完成与未完成情况、缺失与额外段、首个乱序位置的诊断、严重度及各代码计数。顺序按共有 ID 的相对位置比较。逐页和逐角色分别计原文、译文及完成状态，跨页段全局只计一次。译段的保留数和位置均可从产物回读。

缺少保护项是错误，目标额外保护项是警告。数值保留正负、有效精度和范围，并兼容逗号千分位。单位连同相应的数值组成核对键。引文统一括号全半角、空格、分隔标点和短横形式，公式与 URL/DOI 字面值保持精确。图表和公式编号采用原有核验规则。工作流继续对数量变化使用原有更严格的政策。

## 手工续译

1. 确认原始 case_id、范围和真实契约。在工作目录保留现有原文、词表和可读台账。脚本失效且没有清单时，按本页格式写 source_segments.jsonl。无法提取 PDF 时尝试已声明的渲染或 OCR。无可靠文字的单元原地留 ID、已可辨原文、定位及缺口。
2. 在 translation.jsonl 中按冻结顺序为每个原文 ID 保存一条记录，含 segment_id、source、source_location、target、glossary_ids、translation_note、status。仍待译写 untranslated 和空目标，无法读原件写 unreadable 和确切原因，已有部分译文写 partial 并说明缺口。照录使用 preserved。
3. 核对 ID 和原文逐段对齐，再核对词表、公式、数字及单位、引文、链接。手工读回成组的主语、条件、比较、肯否和结论强度。在 bilingual.md 逐段并列原译。使用 qa_report.json 记录 mode 为 manual、已检查项目、各状态数、待核 ID 与原因。只有确实算出时才填写输入指纹。给出可据以续译的下一个 ID。
4. 只有可按实际契约逐字段确认 case_id、状态、类型、实译正文、附件及未完成位置时，才在同目录写临时文件并替换 result.json。未知字段按实际契约决定是否用 null。无法核准时保留上一份有效交付和新工作的恢复点。工具恢复后按同一原文 ID 将手工译段录入批次，再复跑原核验。

## 依赖

核心为 Python 3.8+ 标准库。完整模式校验可使用已有 jsonschema。PDF 用 pdftotext 或 PyMuPDF。OCR、渲染与 Office 按实际环境选择可用工具。随包数据和脚本为原创，示例为合成遥测材料。
