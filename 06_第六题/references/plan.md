# 计划接口

`prepare.py SOURCE PLAN --locator 原件位置` 初建 `source`、原始字节 `sha256`、`style`、`terms`、有序 `rows`。默认拒绝覆盖现有计划。候选按中文和英文标点、学术缩写、段落和结构行生成。对标题、列表、表格、引号、软换行和方法中的符号回看原件；人工可重新划分候选，必须保留顺序和原文覆盖。

```json
{
  "source": "Methods.md",
  "style": {"genre": "journal", "language": "en", "audience": "measurement researchers"},
  "terms": [
    {"concept": "contact resistance", "preferred": "CR", "aliases": ["contact-resistance"],
     "source": "task.md#terminology", "scope": ["M0001"], "first_form": "contact resistance (CR)"}
  ],
  "rows": [
    {"id": "M0001", "locator": "Methods, paragraph 1, sentence 1",
     "before": "The contact-resistance (CR) were measured.",
     "after": "The contact resistance (CR) was measured.",
     "types": ["grammar", "terminology"],
     "reason": "单数物理量配 was，并采用任务指定的首现形式。"}
  ]
}
```

- `before` 是非空逐字文本，外部空白由工具从原稿提取。每行有唯一 ID、原件定位、改句、非空类型和具体理由。可用 `grammar`、`usage`、`register`、`terminology`、`clarity`、`translation`、`format`、`fact-correction`。`keep` 和 `layout` 必须原样。删除须有任务授权、`delete` 类型、空改句和具体理由。初始 `pending` 需有真实处置。
- `terms` 建议列出源规则明确的所有变体，匹配区分大小写，先命中较长形式。用真实 ID 列 `scope`，省略即全文。首现表中 `first_occurrence` 为空表示受控形式没有命中，须回查是否漏列异写。兼用全文与独立摘要的规则时给各自的行范围。
- `separator_before` 仅适用于原稿两行记录间原有分隔为空或单空格的句界。中译英在确实需要的地方写 `" "`。段落空白不会被此字段覆盖。
- `bindings` 为逐字短引对的数组，例如 `[["group A: 5 mV", "5 mV in group A"]]`。另有 `claims` 记录两侧独立判读。`issue` 写需确认事项和暂时处置。`reviewed` 以实际警告键为属性名，值为裁决依据。修正文案后须重跑。
- 机械报告给出 `polished.<原扩展>`、`review.md`、`changes.json` 和 `audit.json`。原稿坐标的行列从 1 起，区间按 Unicode 字符从 0 起、结束不含。BOM 不计入坐标，CRLF 原样保留。报告正文中的原／改内容用代码缩进保留原样。
- 长稿可先按段落切工作副本，定位需保留原件章节和段号。拼接终稿后复查全文术语和跨章数据。版面复杂时使用原生工具回写，把逐句记录和原件锚点保留在合同允许的附件。
