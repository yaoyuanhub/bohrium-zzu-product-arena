# 证据工具与本地微例

工具演示使用随包的 JSON 表格资源。从 Skill 根目录执行 `python3 examples/prepare_tables.py /app/work/q09-demo`，将示意数据写入新的工作目录。下文命令使用该目录；本地调用时可换成自己的可写路径。生产案例直接读取案例原件。

**同一数值、不同实验。** 默认审计同时读取完整定位记录。可选的 claim.target_ref 把主张与独立、可定位的目标产物清单相连。见[运行归属、示例与退出状态](attribution.md)。

**同数字、不同单位。** 可选的 `quantities` 项逐一检查正文和证据中的数值与紧邻单位，按量纲归一后比较。可运行：

~~~sh
python3 scripts/evidence.py audit /app/work/q09-demo/input /app/work/q09-demo/quantity.json /app/work/q09-demo/quantity.md
~~~

账本中 written、written_unit 对应正文，source、source_unit 对应 ref 的摘录，phrase 指定正文适用短语，requires 指定源侧组别或阶段。示例为 5 ms 对 0.005 s。复制示例后若把正文与账本的正文单位同时改为 s，会报告归一后的量值不符。可用时间、长度、频率和电压的常见 SI 符号，完整列表见脚本 UNIT_SCALES。表头与数值分开、复合单位、温标偏移、模糊 OCR、区间、百分比与百分点均回到原始定义核对。比较的是已绑定标量；同量纲的两个不同参数仍需核实其含义和作用对象。

从本 Skill 根目录运行。Python 3.8+，无需安装依赖。示例材料为人工构造的队列回放记录，示意表格保存在 `examples/tables.json`，日志在 `examples/input`，调用请求为“使用同批次计时撰写方法与对照段，给出绝对时间差与复现限制”。`examples/example.md` 为示意输出，`examples/ledger.json` 为可执行证据映射。两个输出仅说明用法。评测时 Agent 使用每例实际输入，按该例契约组织结果。

~~~sh
python3 scripts/evidence.py read /app/work/q09-demo/input/run.txt --find Q2
python3 scripts/evidence.py align /app/work/q09-demo/input/run.txt --key effective_workers
python3 scripts/evidence.py read /app/work/q09-demo/input/timing.csv --at R3C3
python3 scripts/evidence.py audit /app/work/q09-demo/input /app/work/q09-demo/ledger.json /app/work/q09-demo/example.md
~~~

示例正常输出为 `status=checked`，errors 与 needs_review 都为空。复制稿件，将“少用 6 s”改为“少用 8 s”，用副本运行 audit，应定位到时间差的稿件原句。如果同时修改账本原句及 written 并保留原表，算术复核仍会失败。另可把 parallel 工作进程的来源改为先导行，保持正式运行的 requires，检查工具能否提示运行号或组别不符。

**读取。** `read FILE` 输出每条记录的 at 和原始文本。可重复给 `--find` 作大小写不敏感的任一字面词检索，也可 `--at` 精确读取。L1 为第一物理行。CSV/TSV 支持 R2C3（从 1 开始，表头为第一行，支持引号与跨行字段），JSON 支持 J 加 RFC 6901 指针，例如 J/runs/0/seed。先读表头和主键再解释数值。对日志用完整行保留上下文；相同值出现在不同列时用单元格、同一行的主键和表头分别定位。支持 UTF-8、带 BOM 的 UTF-16 文本。二进制表、PDF、页图或含公式文档用环境中提供的工具读原件；需自动核对时先把有稳定定位的摘录保存到工作区，另保留原始文件名、页/表/单元格及提取方式。核对摘录只说明转录后的文本一致。

**跨材料查参。** align 接受多个文件与一个或多个已知参数名。按显式赋值、命令行 flag、JSON 叶键或表头定位候选，保留节名或同一行上下文。示例会同时列出 Q2 的 2、6 和先导批的 8。distinct_shown 只表示已显示的字面差异；按组别核实后才可判为矛盾。复杂继承、表达式、自然语言、嵌套数组中的无名元素和公式均需回原件理解。输入参数名不会自行扩展为相似的科学概念。read_errors 与 omitted 标明局部失败及截断。

**账本。** 根对象 claims 数组。每条 id 唯一；text 为定稿中恰好出现一次的连续原文（可选含段名的长片段）。sources 按序列出相对输入根目录的 file、at 和该位置逐字短摘 quote。引用编号 ref 从 1 起算。同一事实取多份材料时分别列明。下列字段按主张使用：

| 字段 | 含义 |
|---|---|
| scope | written 为正文中的对象、阶段或组名，source 为该 ref 摘录中的原词。翻译及别名对应关系须人工复核。 |
| numbers | written 与 source 填字符串数值，精确匹配各自完整数字，允许等值写法。含多组参数的同一句话给每个值加 phrase（含组名及数字的正文短语，如“serial 组使用 2 个工作进程”）。ref 指向该值的来源；requires 可列举必须同处摘录中的 run、phase 和组别标记，以拦截串组。另行核对单位与量纲。 |
| derived | written 取稿中数值；op 可用 difference、sum、mean、product、ratio、percent。difference 是首项减次项；percent 是首项除以次项乘百。operands 顺序存放来自某 ref 的 source 数值，或嵌套的 op 和 operands。可用 places 显式指定小数位（十进制、半偶舍入）。单位换算需有可解释的计算链，若约定舍入或公式不在支持范围则在附录记录并人工核算。 |

**审计。** `audit ROOT LEDGER DRAFT` 是只读检查。退出码 0 表示本次登记的机械检查通过，1 表示已发现冲突或错误，2 表示输入或账本整体不可用，3 表示存在须回到原件核实的身份归属。遇到 1 仍应读取 needs_review。unbound_tokens_count 及前 40 个位置提示未绑定到通过项的数字，包括编号、图号、版本号、单位指数等；逐项判断是否需要新增来源。相同段内同形词、左右列的语义、译名、原图转录及因果表述仍要读原件核对。无数字的步骤也要保留来源。复杂文稿待审数字过多时对方法正文与参数表分别运行。本工具只检查已登记的账本与可编辑文本，结构化结果的字段和文件路径由[案例契约检查](contract.md)核对。
