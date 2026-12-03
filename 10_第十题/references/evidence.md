# 事实台账和验收记录

给每个重要的变化分配编号。建议列出：任务要求、来源文件及页/行/字段、来源原文或数值、成稿文件及标签/单元、操作、核验方式、状态、未决问题。页码区分 PDF 物理页与印刷页。保留推导关系和证据上下文。输入包、正文、附录互相冲突时列出各自定位和对结论的影响。不要把“缺材料”“多种解释”“执行失败”合并成同一状态。

## 有固定位置的值

从 example/checks.json 的结构开始，运行：

    python3 "$S/scripts/check_facts.py" checks.json /input/材料目录 /app/output/manuscript /app/output/evidence/values.json

每项有唯一 id 和 source/target 两个定位器。file 相对于相应目录；anchor 是唯一匹配一行的原文字串。同一行的 column 从 1 计，separator 为逗号、制表符等单字符或 LaTeX 的 &。literal 用于单行引文 key、符号或短语；只在所选行中检查。省略 column 和 literal 时比较整行。比较保留大小写、正负号、有效位数、单位与顺序，仅归一化 Unicode NFC 及空白。遇到多行 CSV、复杂跨行 LaTeX 单元、宏展开、不同记数法、翻译或推导时，单独审读或复算并写明转换依据。

每项输出匹配值、实际行号和文件哈希。mismatch 指两个值不等；unverified 指定位失败、源文件缺失等，需查原因。对 PDF，可先保存带分页标识的文本派生物并登记原 PDF 的哈希、页码及生成命令；公式或 OCR 读数需回到原页。单个字面值相等只覆盖这一项；应同时核对表头单位、样本组和统计定义。改变一处数值后重编，观察 PDF 正常而台账能指出哪一行哪一列变了。

## 按完整表头寻址与数值传播

见 example/checks-grid.json。定位器给 file 和 grid。每层 headers 明确给唯一 anchor，列由完整 column_path 指定；行用 row_keys 的一基列号与整格文本匹配，可以组合组别与样本。源、目标独立定位。TeX 的 separator 为 &，支持单行及明确的 \multicolumn；CSV 支持引号及跨行记录。CSV 合并表头仅在该层显式声明 fill_right 时向右继承；仅在权威原表体现该继承时启用。start/end 可限定单表区间；notes 用区间内唯一的单位或脚注锚点约束适用范围。遇竖向合并、宏生成列、跨行 TeX 单元、同名表头或无法消歧的行，保留 unverified 并对照原页还原。

派生项可提供 unit_source 与 source_unit 锁定原件单位，denominator 与 percent/ratio 表达式的分母相核。relative percent 以差除基线再乘 100；百分点差是两个原百分数之差。按材料选择 rounding（half_up、half_even、toward_zero），places 决定小数位。fixed_places 为真时同时核展示精度。多处同量值写在 also_targets，逐处从实际稿件定位。原始数据只给已舍入值时说明精度边界，缺相关性和定义时记录原因。请将失败的必核点列入结果限制。

## 交付清单

| 验收点 | 应能打开的证据 |
|---|---|
| 所有指定修改与模板字段逐项实现 | 要求与目标位置的清单、逐项修改记录或 diff |
| 可从交付目录复建 | 主入口、相对路径资源、引擎/后端版本、命令、干净构建轮次与最终日志 |
| 版面和语义正确 | PDF 页码与查验对象，关键事实的源位置、目标值或复算 |
| 公开增益记录可复核 | 相同输入及环境下的修改前后记录，分别标明是构建器对照、故障注入还是 Agent 对照 |
| 原输出合同可用 | case_id、原字段及类型、有效文件路径、限制及处理结论 |
