# 范围、表格与数值

先从签发文件的唯一整行确认实验组。标准化匹配支持原名，别名、多组并提、排除、否定及同名组交回原件裁定。保留实际行键和可读列名。只有原件明确用空单元表示跨列父表头，才用 `--carry` 或 `fill_right`。

~~~sh
python3 -B scripts/scope_table.py data/observations.csv --brief data/signed.md --anchor 'Revision scope:' --where 1 warm --carry
python3 -B scripts/check_facts.py facts.json data out/paper work/facts.json --brief data/signed.md --scope-anchor 'Revision scope:'
~~~

标量定位器用 `file/anchor/column/separator`，`column` 一基。行锚接受唯一整行或唯一行首短引；记录整行与实际行号。要定位字面片段再给 `literal`。网格定位器用 `grid` 的 `headers:[{anchor,fill_right?}]`、`column_path` 和 `row_keys:[{column,is}]`。可选 `start/end/notes/separator`。CSV 用真实引用字段和多行记录。TeX 按顶层 &、花括号、转义及明确的 multicolumn 展开物理列，宏生成列、复杂跨行或竖向合并需读原表与真 PDF。两端定位各自声明文件和表格位置，并独立和签发组核对。

字面核验写 `id/source/target`。复算写 `id/definition/unit/operands/expression/places/target`，可加 `denominator/rounding/fixed_places/also_targets`。比率的分母可用操作数 ID 或 ID 数组显式列出。结果用 Decimal 由原字串计算。操作节点是数组，例如 `["difference",["ratio","T","Nt"],["ratio","C","Nc"]]`；支持 sum、mean、product、difference、ratio、percent。percent 的值为 100×分子/分母。将单位定义和来源放进文字或 `unit_source`，需核操作数自身单位时在位置中给 `unit`。有且仅有数值时，回读列头或脚注确定量纲。默认 half_up，也支持 half_even 和 toward_zero。

若修订中一条物理周期被拆成两个采集记录，从原件确认分子贡献、周期去重规则与对照适用范围。从原始量复算再舍入，未测组无可算率。用结果、表注、摘要和译文各自的实际定位器验证各处。涉及比较方向、因果强度及分母语义时，数字匹配之后还要核正文。
