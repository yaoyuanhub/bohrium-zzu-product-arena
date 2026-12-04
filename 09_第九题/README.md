# Traceable Methods v1.1

用于从已完成或已记录的科研工作中整理方法与实验章节，支持新写、限定范围改稿及证据复核。Agent 负责读原件、作科学判断和写正文。随包脚本检查定位、候选参数、运行归属、数值、覆盖和结果契约，还可复算独立单位的配对结果和查询勘误下游。

## 使用

1. 让 Agent 读取 [SKILL.md](SKILL.md)、案例任务、材料和结果契约。给出目标段落、稿件语言或模板，以及可读的实验记录。请它交付契约要求的编辑件与证据。
2. 文本检查工具使用 Python 3.8+ 标准库。PDF 原页、OCR、Office 创建与真实渲染使用案例环境声明的工具。按需要调用 [工具说明](references/tool.md)。
3. 关键科学表述回到真实材料核对。引用的条件、归属或重复设计有缺口时，在作者待核项写清范围和需要的原件。

## 可复跑的合成示例

合成场景是往复位移台计量。阅读 [任务](examples/input/task.md)、[配置](examples/input/controller.json)、[日志](examples/input/run.txt)、[基线说明](examples/input/reference.txt)、[例稿](examples/output/section.md)、[参数表](examples/output/parameters.md) 和 [结果](examples/output/result.json)。CSV 源表由示例命令生成，装置与量值均为示意。[结果模板](examples/result-template.json) 对应 [本例契约](examples/input/case.json)。case_id 保持整数，status 取本例枚举，deliverables 指向输出根的稿件与参数表，sources 指向输入材料，changes 与 author_checks 记录改动和待核。新案例按自己的字段和状态重组。

从安装目录以外运行。下例使用 POSIX shell，可将 SKILL 设为解包目录绝对路径。

~~~sh
SKILL=/absolute/path/to/traceable-methods
WORK=$(mktemp -d)
python "$SKILL/examples/prepare_tables.py" "$WORK/demo"
python "$SKILL/scripts/inventory.py" "$WORK/demo/input"
python "$SKILL/scripts/settings.py" "$WORK/demo/input" --key dwell
python "$SKILL/scripts/evidence.py" read "$WORK/demo/input/observations.csv" --at R2C3
python "$SKILL/scripts/contract.py" inspect "$WORK/demo/input/case.json"
python "$SKILL/scripts/review.py" "$WORK/demo/input" "$WORK/demo/ledger.json" "$WORK/demo/output/section.md" --case "$WORK/demo/input/case.json" --result "$WORK/demo/output/result.json"
python "$SKILL/scripts/bind.py" "$WORK/demo/input" "$WORK/demo/sources.tsv" "$WORK/demo/marked.md"
python "$SKILL/scripts/paired.py" "$WORK/demo/input/pairs.csv" --id unit --left initial --right final
python "$SKILL/scripts/impact.py" "$WORK/demo/corrections.tsv" --changed footnote
~~~

生成的编辑件在 WORK/demo/output，运行日志和表格在 WORK/demo/input。清点、定位及契约检查成功时返回 0，示例回读因校准缺口和共享源回看返回 3，正文及结果仍可使用。[八项核验与降级](references/verification.md)
