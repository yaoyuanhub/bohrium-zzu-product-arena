# 从表格复算，从草稿生成证据映射

工具演示使用随包的 JSON 表格资源。从 Skill 根目录执行 `python3 examples/prepare_tables.py /app/work/q09-demo`，将示意数据写入新的工作目录。下文命令使用该目录；本地调用时可换成自己的可写路径。生产案例直接读取案例原件。

均使用 Python 3.8+ 标准库。在本 Skill 根目录可复制以下两项演示。

## 同一单位的两次测量

~~~sh
python3 scripts/paired.py /app/work/q09-demo/input/timing.csv --id run --group group --value elapsed_s --left serial --right parallel
~~~

读完整表头与纳入规则后使用。左、右组必须有相同的实验单位和量纲。示例按 run 配对，Q2 两侧来自表的 R2、R3，右减左为 −6 s，绝对差为 6 s，相对组均值变化为 −40%。仅一对，不能估计运行间变异。论文若用“节省的时间”作正值，应在正文说明方向。

宽表以 `--left 左测量列 --right 右测量列` 取数，省略 group 与 value。复合主键可重复给 --id，用 --where 列=值 选择阶段、版本或有效记录。默认拒绝同单位同组多记录；只有独立材料明确各技术重复应等权时才用 --repeats mean，此时先在每单位每组内求均值。两侧有缺值或少一组时列为 incomplete_units，不插补；对照预定纳入名单检查完全未出现在表内的单位。复核 filters、filtered_rows、other_group_rows、每侧 source_rows、complete_units，再从 summary 取任务所求量。relative_change_of_means_pct 为两组均值之差除以左组均值乘百，左组均值为零时返回 null。不同分母、独立组、非等权问题和区间估计另按原设计处理。退出码 0 表示有可计算的完整对，1 表示没有完整对，2 表示参数或数据不满足计算条件。

## 只抄一次正文和来源

~~~sh
python3 scripts/bind.py /app/work/q09-demo/input /app/work/q09-demo/index.tsv /app/work/q09-demo/marked.md
~~~

工作索引为无表头的 UTF-8 TSV，三列依次为短编号、相对输入根的文件、定位。支持 L8、L8-L10、R3C5、J/runs/0/seed 等地址。标记草稿在需要核对的一段文字前写 {{#}}，后写 {{@编号1,编号2}}；并排的片段可表达不同证据范围。成功时，输出 JSON 的 article 是编辑稿，claims 保存原句、Unicode 字符起止偏移（从 0 起、右端不含）及编号，sources 为逐字摘录目录。可一次写入工作区后组装结果：
~~~sh
python3 /skills/weekly-skill/scripts/bind.py /input /app/work/index.tsv /app/work/marked.md > /app/work/compiled.json
~~~
检查退出码为 0 后再读取输出。未知编号、缺失定位、重复定位编号、损坏或嵌套标记会报错。对论文只能从页面图查到的内容，直接注明原页、图号、面板和所见，或使用经核对的提取物并保留到原页的路径。实际引文是否支持观点、单位和推论仍须阅读上下文。若案例只要短段落且两三个来源，直接手工定位即可。

## 同一更正牵涉正文、表格或译文

先在人能读懂的范围内认定究竟改了哪件事实，例如“补表 S2 次要指标的排除规则”。主要指标和次要指标分别登记，即使都来自同一个 PDF。若勘误只改了一行，就以该行或对应事实为起点。覆盖多个地方时再用以下命令找齐登记过的下游位置：

```sh
python3 scripts/impact.py /app/work/q09-demo/revision.tsv --changed secondary_rule
```

登记表是 UTF-8 TSV，五列表头为 `id`、`kind`、`depends_on`、`scope`、`location`。每行的 id 唯一且不含空白；kind 为 source、fact、claim 或 gap；depends_on 使用以空格分隔的上游 id，原始来源可为空；scope 标明指标/对象/阶段；location 给出原件或输出位置。派生分母和估计值可以登记为 fact 并依赖其他事实。中英文段落、参数表可分别登记为 claim。先确认实际依赖，再填入登记表。

可重复给 `--changed`。工具按先上游后下游的顺序输出 review，via 给出触达这一行的直接上游。示例应找到次要指标分母、中英文正文、表项，以及重新计算所需的记录；主要指标有独立的分析集。未知引用、重复 id、依赖环等会返回错误。将清单逐项与成稿对照，再在全文按旧值/术语/图表号查找漏登记的位置。工具只处理显式登记的依赖；它不判定勘误权限、不改稿也不重算数值。简单局部改稿手工核对即可。
