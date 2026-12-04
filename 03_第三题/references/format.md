# 底稿与锚点字典

底稿是 Skill 的中间数据，案例的 output_contract 决定最终 JSON。两者字段重合时可以复用。完整可解析的输入见 ../examples/ledger.json。

有明确读者问题时，底稿顶层可加 `"answers":[{"question":"在哪些情形下观察到差异？","claims":["C2"]}]`。生成的笔记按问题呈现结论和证据，再给出原文阅读顺序。论文卡保留每项主张的来源 ID、条件和状态。

如需报告两组读数的差，对同一指标可在主张上加 `"derivation":{"operation":"difference","operands":[{"label":"甲组","value":"12","evidence":0},{"label":"乙组","value":"8","evidence":1}],"value":"4","unit":"lx"}`。evidence 从 0 起编号；也可同时指向含有两项读数的同一条引文。左操作数减右操作数。必须说明原值的单位与含义；比率、百分比换算及其他公式另在正文详细交代，须读者复核。视觉证据必须来自实际看过的页或区域。

最终文件优先使用 case_output.py 生成。简单字段表、必填字段名单、嵌套字段表可直接检查。复杂标准 JSON Schema 优先使用环境中已有的 jsonschema；缺少该库且内置检查不能验证关键词时，错误会指明需要核对的契约。自然语言约束仍需要逐条对照。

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

ledger 命令检查来源与主张编号、块内唯一匹配、显式数值、减法复算和父节顺序。核验者须回到原图表核对组名、方向、单位与分母，并判定论文能支持的归因范围。
