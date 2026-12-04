# 操作与记录格式

## 原件和定位

Python 3.8+ 支持 TXT/Markdown 与主工作流。read_source.py 的 --first 和 --last 是包含端点的物理页号或文本行号，--layout 为 PDF 提取布局。PDF 优先调用 PATH 中的 pdftotext。命令失败时可用已安装的 PyMuPDF。抽取记录的 PDF 行号是提取行号。印刷页标、栏号、图表位置应从实际页面人工补入 anchor。Markdown 抽取保留原文标记和行号，标题与紧接正文或表格同组时，在冻结前按任务需要拆成有独立锚点的块。

将清单保存为 JSON 对象。blocks 是阅读顺序，每项至少含 id、source、anchor。pages 是已知的严格递增物理页号数组。跨页段在 anchor 分别写两段位置。在清单冻结前比对页面首尾，保持原样文字和必要标记，避免凭自动断行判断新段。protected 是必须逐字重现的原文字符串，按实际出现次数核验。

按清单里的物理页打开首末页及疑难页。文本排版异常时可用第二种抽取方式交叉比较。扫描页或图片内公式、表格使用已声明的渲染与 OCR 工具，并肉眼核回任务所需内容；OCR 缺失时可从清晰的原图整理。无法取得原页或无法辨认时，在具体块的 source_issue 写原因，空 source 使用 unreadable；仅在能读回时才清除缺口。warnings 列真实影响完整性的全局缺口，普通提取提示留在 extraction_notes。错误标签不改变论文事实。

## 词表与译段

术语表是 JSON 数组，每项有 source、target。aliases 是允许的目标变体；ids 限定生效段；case_sensitive 同时作用于源词和目标词；bind_quantity 标记需要核对量值归属的组名。显式译名改动用 glossary TERMS --reason REASON。核验按句和出现次数保留证据，拉丁词有边界，长重叠变体先匹配且不重复计数。

批次为 JSON 数组。每项有 id、text，可带 status、note、term_links、review_notes。translated 是默认值。partial 同时带上已有译文和具体缺口。unreadable 的 text 为空并说明原因。retained 原样照录并解释任务为何要求保留。若任务给已有译稿，可先通过 apply 接纳原稿，再逐段修订。改动已接纳段应使用 apply BATCH --reason REASON；同一批次重放不增加修订。原文与锚点若随译段传入，必须与清单严格吻合。

例如原句两次出现 reference channel，为保留流畅中文只写一次“参考通道”，可给两个源词各写一条记录，term 为 reference channel，source_sentence 为 1、occurrence 分别为 1 和 2，target_sentence 为实际译句序号，kind 为 merge，quote 为该译句内唯一且覆盖同一译名的片段，reason 解释合并后两个动作仍明确指向同一个通道。ellipsis 用可回指的唯一吻合片段并写明先行词。reorder 逐次标出移动后译句的唯一译名片段。断句与序号以 audit.json 和脚本的 term_review.sentences 为准。人工核对标点变形、缩写、调序及省略后再提供这些记录。

对 quantity_alignment 和 semantic_signal 复核绑定及语义；机械提示与原件语义相容时，可写 review_notes 数组，每条给 code、能唯一定位的 source_quote 和 target_quote、说明证据的 reason。存在并列组或多值时指明每值所属列与组。先修正确实改变语义、数值或术语的译段。数值比较保留精度、范围、指数与单位，词表不足、非中英语种、复杂表格、跨句比较和公式图像仍需原件对照。属于 URL 或 DOI 的句末标点或特殊尾缀应列入 protected。

## 续译和结果契约

所有 workflow.py 命令重复传入 --work 与 --output，使用独立的工作状态与输出目录。一份输出对应一份 checkpoint。start 冻结 case、清单和词表。next 优先未处理段，其次部分译段和待修段。已标 unreadable 的段在单独字段可查。apply 完整校验整批再写 checkpoint。写者锁在 WORK/.writer.lock，残留锁先检查记录的进程和工作归属再清理。异常后使用 refresh 从 checkpoint 重建 alignment.jsonl、audit.json、bilingual.md 与 contract-check.json。

默认字段为 case_id、status、sections、sources、uncertainties、change_records；常见段字段为 id、locator、original、translation、pages，实际有物理页时才产生 pages。默认状态 partial 与 complete。若实际契约不同，传 --adapter MAP；按实际必填字段和示例值填写适配。以下是嵌套映射的形状，字段名和值只作示范。

```json
{
  "paths": {
    "case_id": ["meta", "case"],
    "status": ["meta", "state"],
    "segments": ["content", "translations"],
    "sources": ["meta", "evidence"],
    "uncertainties": ["meta", "limits"],
    "changes": ["meta", "changes"]
  },
  "section_fields": {"label": "id", "at": "anchor", "from": "source", "to": "translation"},
  "states": {"partial": "in_progress", "complete": "verified"},
  "base": {"meta": {"language": "zh-CN"}}
}
```

自定义 paths 需包含 case_id、status、segments，可按真实契约略去可选概念；路径成员是对象键，彼此不能重叠。base 填入实物名称及有来源的任务专有字段，保留原类型。支持的段记录包括 id、anchor、source、translation、pages、status、note、source_issue、term_links、review_notes。--sources 与 --uncertainties 接收数组，形状按案例需要填，正式交付前核对真实来源和待查原因。部分结果的 segments 包含有文本的译段，未译块仍可在 alignment.jsonl 及相应不确定项查看。始终保持实际 case_id 的值和类型。

支持 output_contract 直接给出 JSON Schema 或通过 schema 字段提供。安装了 jsonschema 与 referencing 时按声明的 JSON Schema 方言执行完整校验；缺少这些库时按标准库子集检查类型、必填、属性、数组项、枚举、长度、范围和常用格式约束。子集外的约束写进 manual_checks，应切换到已有的完整验证器完成核验。若遇到引用，装载环境提供的相应 schema 后核对；程序只使用本地及文档内引用。文字或字段说明式合同需逐字段手查，确认后由 finish --confirmed 交付。结构未通过时在 WORK/result.candidate.json 看候选，OUTPUT/result.json 保留已通过的版本。candidate_written、partial_fallback_written 和 result_available 可判明上一步产出的状态。若完整状态因契约失败，流程尝试发布符合契约的真实部分结果。

独立核验运行 python scripts/review.py INVENTORY TRANSLATIONS --glossary TERMS --out DIR。工作流 finish 的退出码为 0（完成且确认）、1（仍有缺口或尚未确认）、2（输入或读写错误）。用确认选项之前核验译文和范围，并读回真实契约、文件名和附件。审计报告用于找回待查处，最终科学判断依赖原件。

## 依赖与示例来源

核心 Python 仅使用标准库。可选程序及库为已有的 pdftotext、PyMuPDF、jsonschema 与 referencing。渲染、OCR 与可编辑 Office 工件使用任务环境中现有工具并进行检查。脚本与示例为本版原创，示例数据为合成材料，未包含第三方论文、代码或正式案例。
