# 底稿与锚点字典

底稿是 Skill 的中间数据，案例的 output_contract 决定最终 JSON。两者字段重合时可以复用。完整可解析的输入见 ../examples/ledger.json。

| 字段 | 语义与约定 |
|---|---|
| title | 实际论文标题或材料标识。作者、年份和 DOI 以原件为准，留意被引论文的题录。 |
| sections[] | id、title、role 为必需字段；子节加 parent 指向已出现的父节。保持原文顺序，role 解释该节在论证中的用途。局部阅读标清覆盖范围。 |
| claims[] | id、section、field、text、evidence 为必需字段。field 可为研究问题、数据、方法、结果、结论、限制，或案例更具体的字段。text 是可以单独引用且带有必要限定的句子。conditions 补足比较组、适用范围或估计口径；terms 收录检索词和作者定义的同义表达。 |
| state | reported（作者报告），inference（读者推断，给推断依据），conflict（两种报告，至少两处证据）。文献未报告的字段转入 gaps，不为它编造正面引文。 |
| evidence[] 文本 | block 指向索引，如 D1.B0005；quote 为可唯一回查至该块的连续短引，保留原语言。按需追加 values 数组标明须与该短引逐个核对的原始数值，写成字符串。复算指标要另写操作数、公式和取整方式。长段多处命中时扩大上下文；不拼接非连续原句。 |
| evidence[] 图像 | doc 指向索引文件，visual 具体到物理页及图号/版块/坐标或表行列，observation 描述实际观察，另记人工或渲染方式。适用于实际看过的图表；软件仅标记待人工核对。 |
| evidence[].cells | 可选。对同一文本块内有表头、第一列为行标签的竖线分隔表，用例如 `[{"row":"控制组","column":"有效样本数","value":"18"}]` 验证唯一行列交点。把另一个真实单元格的值错抄过来同样会报错。表头跨页、合并单元格或重复标签时回看原表，使用人工核验的视觉锚点。 |
| gaps[] | field、state、scope、reason、next。state 可用 not_reported、unreadable、missing_input、conflict、not_applicable、tool_failed。scope 列已查文件和章节；next 给具体接管位置或所需材料。 |
| 案例结果 | 按实际约定写 case_id、各主结果、sources、status、uncertainty、changes 或约定的等价字段。来源记录给出材料名、定位、短引或图像观察；说明机检与语义复核范围。不得为补齐数组制造事实。 |

文本位置使用原文件行号；HTML 与 PDF 中“extraction L”是提取文本行，读者还需文章标题路径或 PDF 物理页、图表号。PDF 物理页从 1 计数，印刷页码另记，二者不要混用。对 PDF 中没有自动识别的章节，Agent 应按页面实际标题填写 sections，并在结果中补入自然位置。索引中的 SHA-256 标记材料版本。确定 evidence 对应的原文数字后，读者仍须核对对象、单位、比较方向、分母和因果强度。

检查范围：ledger 命令检查引用、唯一块内匹配、显式数值、父节顺序；审查清单收录独立数字和视觉证据。contract 命令支持简单字段-类型表及 JSON Schema 的 required、properties、items、type、enum 子集；其余约束、语言和问题覆盖以案例逐项核实。正式资源不依赖网络或额外 Python 安装包。
