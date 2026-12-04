# 命令接口

以下 SCRIPT 指安装树内 scripts 的绝对路径。脚本输出 UTF-8 JSON。相对材料路径使用正斜杠。

| 脚本与参数 | 输出及使用 |
| --- | --- |
| inventory.py ROOT [--exclude RELATIVE_FILE] | 排序 items 和 errors；识别控制、文本、原生、大文件、链接、不可读。 |
| settings.py ROOT [--file RELATIVE_FILE] [--key KEY] [--exclude CONTROL] [--limit N] | candidates、scope_findings、issues、omitted。小型原件默认扫描；大文件可局部查读或显式指定。 |
| contract.py inspect CASE | 标识、原约定、机械约束和待人工解释项。 |
| contract.py check CASE RESULT --output-root OUT [--artifact JSON_POINTER] | 错误、待核及状态；可重复指定输出路径指针，支持字符串或列表。 |
| evidence.py read FILE [--at LOC 或 --find LITERAL] [--limit N] | 完整记录或匹配行。 |
| evidence.py align FILE ... --key KEY [--limit N] | 每原件的候选赋值、锚点、上下文、截断和错误。 |
| evidence.py audit ROOT LEDGER DRAFT | 逐句定位、精确摘录、作用范围、数字和实际归属。 |
| review.py ROOT LEDGER DRAFT --case CASE --result RESULT [--artifact POINTER] | 汇总逐条审计、六要素、归属提示、契约和回读事项。结果所在目录作为默认输出根，可用 --output-root 指定。 |
| bind.py ROOT INDEX MARKED_DRAFT | CSV/TSV 三列 id/file/at。标记 {{#}}正文{{@id1,id2}}。返回去标记稿、来源及从 0 起的 Unicode 半开区间。 |
| paired.py TABLE --id KEY --left LEFT --right RIGHT [--group GROUP --value VALUE] [--where FIELD=VALUE] [--repeats error 或 mean] | --id 可重复或逗号分隔；宽表用左右列，长表用组和值。返回纳入、缺对、筛除、源行及配对描述统计。 |
| impact.py REGISTER --changed ID | 读取 id/kind/depends_on/scope/location。依赖用空格隔开；--changed 可重复；返回按依赖排序的所有已登记下游。 |

审计与回读退出码为 0（登记项机械通过）、1（发现错误）、2（输入不可用）、3（有待核）。工具状态供内部复核，最终状态遵循案例定义。管道保存输出时保留 UTF-8，Windows PowerShell 可用 Python subprocess 捕获原始字节。

numbers 填 written、source、ref，可加 phrase 和 requires。quantities 加 written_unit 和 source_unit，支持常见时间、长度、频率、电压、百分比、百分点；表头可用 Value (mV) 或 Value [mV]。same_passage 写 ref、subject、condition，两段词须在同一原摘和记录。scope 写 ref、written 和 source。混合语句拆成可对应的小主张。

derived 填 op、operands、written 和 written_unit；每个操作数给 ref、source、source_unit。difference 用第一项减第二项；ratio 和 percent 第一项作分子，percent 乘 100；sum、mean、product 按列出顺序。舍入给 places 和 rounding（half_up 或 half_even）。零分母 written 为 null，phrase 锚定正文的“未定义”或等义提示。无法机械表达的计算另附可回查表。配对脚本的相对变化分母是左均值，零分母为 null，数值由 Decimal 以字符串返回。
