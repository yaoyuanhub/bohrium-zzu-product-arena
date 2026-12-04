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
- `terms` 用稳定的 `concept` 和真实行 ID `scope` 区分同名异义及独立摘要、正文、图注。`aliases` 是待统一异写，`source_forms` 是原语形式，`equivalents` 是任务允许保留的缩写或等义目标形式。用 `source` 给权威定义和位置。匹配区分大小写、优先较长词形，并跳过配对引语、行内公式和代码。`first_occurrence` 给出实际目标形式和原件位置。某个受控概念再无任何已知形式时，在原句 ID 产生 `term:n:missing`。后文只剩受控异写也会提示。
- 同一源行拆成多句时，其 `after` 包含整段改文。确有授权且需要跨行移动或删除概念，在源行填 `"term_actions":{"概念ID":{"action":"move","to":"M0003","reason":"任务授权和实际原因"}}`，或使用带 `reason` 的 `delete`。迁移目标须在词表范围内含允用形式。审核理由解释同义、上下文及保留依据。
- 相邻中文句无分隔、均明确改为英文且第一句已结束时，脚本自动加句间空格，原／改间距保存在逐句记录。`separator_before` 可显式覆盖空或单空格，段落和结构间距不受影响。双语对照继续用同一源 ID。
- `bindings` 为逐字短引对的数组，例如 `[["group A: 5 mV", "5 mV in group A"]]`。另有 `claims` 记录两侧独立判读。`issue` 写需确认事项和暂时处置。`reviewed` 以实际警告键为属性名，值为裁决依据。数字、单位、关系符、组序、引文位置、命题和概念消失在报告中优先显示。图表语言形式或数字引文分隔得到确认的等价变化可直接归一比较。合法的人工裁决写一次简短的证据说明，修正文案后重跑。
- 一个确定规则需裁决多个告警时，在计划顶层用 `review_sets: [{"rows":["M0002"],"keys":["numbers","units"],"reason":"底稿和换算依据"}]`。逐项查过原件后仅列实际能由该理由裁决的行和键；行级 `reviewed` 可记更具体的依据。告警与裁决都保留在审计。
- 机械报告给出 `polished.<原扩展>`、`review.md`、`changes.json` 和 `audit.json`。原稿坐标的行列从 1 起，区间按 Unicode 字符从 0 起、结束不含。BOM 不计入坐标，CRLF 原样保留。报告正文中的原／改内容用代码缩进保留原样。
- 长稿可先按段落切工作副本，定位需保留原件章节和段号。拼接终稿后复查全文术语和跨章数据。版面复杂时使用原生工具回写，把逐句记录和原件锚点保留在合同允许的附件。
