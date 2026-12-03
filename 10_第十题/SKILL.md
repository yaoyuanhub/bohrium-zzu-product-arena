---
name: tex-evidence-build
description: 用于依据科研原件起草、改写、校对、双语写作或迁移、编译可编辑 LaTeX 稿件，核对材料冲突、公式、表图、引文和跨章节修改，按给定模板与结果合同交付。
---

# 科研 LaTeX 写作与编译 · 5.0.1

先读 /input/case.json、task.md、environment/resources.yaml 和实际原件。S=/skills/weekly-skill；清单相对路径自清单目录解析。在 /app/work 处理，在 /app/output 留可编辑稿、实际合同所需产物和 result.json。遇限时先保留已完成部分。全案预算 900 秒、64 次请求、每次 16384 tokens（含推理）。

## 先决定要写什么

把写好正文和完成合同当作停止条件。已读到正确的表、已核完原件且仅有少量修改时，直接编辑并最终构建一次。多处传播确需定位才运行 verify。没有要求另写的报告保存在工作目录，无需为它们多轮改版。优先使用模板自带的可靠配方，并预留最终构建时间。

用一句话确定读者读完要能回答的问题，找出合同要求的文件、语言、字段、格式和模板。确定原稿、素材、勘误、最终模板分别是哪一份。先打开最关键的原件；读表头、脚注、单位、图例及适用条件。只需改一句且依据清楚，直接写和复读。若多份材料相冲突、稿件很长或旧稿可能有错，用下面入口同时从任务和草稿抽线索。字段含原件页码或文本行号；发现 unreadable 或无命中要另开原件。检索排序仅帮助选读。来源和原稿分目录能避免旧稿排挤原件。

    python3 "$S/scripts/manuscript.py" discover ORIGINALS --draft PROJECT --task task.md --report /app/work/passages.json

默认把任务说明用于提问，排除材料目录根的 task.md、case.json 和显式 --task 文件的自命中。若任务本身给出了唯一原始观测值，可加 --include-brief 并标明该事实来自任务。

先在原件独立读出正确对象、时点、组别、分母和单位，再审旧稿。来源有分歧时核签发人、修订范围、测量定义；只有同口径才能相减或比较。数据写“显示”，设计支持因果时才写“导致”。拆开并列论断，对每个引文打开对应原文，无法支持的外推要删、缩小或明确尚待验证。扫描页要实看表格/图页，记录页号。公式中把量、指标和约束写清，再检查换基准、零分母和有效位数。

## 写出作者能用的正文

保留目标模板与作者术语。摘要围绕读者的决定写问题、方法、最重要的结果和适用边界；方法让人能重做；结果紧跟比较对象与定量差异；讨论只解释材料允许的范围。不同体裁按任务裁切。新稿先交可读草稿；修改旧稿保留无关文字。把核心更正沿摘要、方法、公式、表、图注、结论和双语版本传播。译稿逐项核术语、方向、单位、否定与限定。再从读者角度通读最终文件：关键问题能否从正文得到明确答案？是否把一个局部结果说成普遍结论？

多文件或多轮实质修订时，把有争议的科学裁决和**每个受影响落点**记为短清单，用原件和实际成稿重读；可声明需消失的具体旧表述。新一轮先保护前一轮合同要求保留的版本。限定结论写清尚缺什么；确实未解决的事项标 open。格式、示例和复验见[决定记录与写作](references/decision-writing.md)。

    python3 "$S/scripts/manuscript.py" verify decisions.json ORIGINALS PROJECT --report /app/work/decisions.checked.json

## 按本案风险调用工具

| 改动 | 操作和验收 |
|---|---|
| 多入口、公共宏、期刊模板、匿名或学位格式 | 用 build.py inspect PROJECT 定根文件；保留目标类、必填字段和字体。在成稿确认页首、匿名、双栏或附录。见[源码与模板](references/project-template.md)。 |
| 多行公式、定理、上下标、推导或编号 | 用定义推一遍；读最终公式的断行、符号、编号及引用。见[公式与表格](references/math-tables.md)。 |
| 合并表头、数值、图表和浮动体 | 选定组别与完整表头后重算；数值、百分点与相对增幅分别验。过宽时重构表头、列或浮动范围；打开最终页查看边缘、脚注与邻接正文。见[证据检查](references/evidence.md)。 |
| 编号迁移、引文或文献后端 | 核句子指向正确对象，查引文挂接的分句与文献真实支持范围；有关键语义绑定才加 --bindings，有迁移比较才加 --baseline。见[对象与书目](references/bindings.md)。 |
| 构建报错、数据依赖、特殊模板 | 走模板实际配方，核首个可解释根因与具体文件行号，使用真实发行版、后端、宏包、资产。见[修复与构建](references/repair.md)。 |

    python3 "$S/scripts/build.py" build PROJECT --main main.tex --engine pdflatex --record /app/work/final-build

用实际指定引擎；可选 --recipe latexmk 或 latexmk-ps。自定义构建保留原命令与同等记录。把本次生成的 PDF 与相应可编辑源码交付。开最终 PDF 检查难表、公式、引用、缺字及邻页。缺父稿可包装试编，但标明目标模板验证边界；缺专有类、字体或原始证据时仍交付可用部分，列恢复步骤与未解决项。

## 按真实合同发布

原样保留 case_id 和合同字段。按要求给作者可定位的来源、修改记录、限制和复建方式。先写同目录候选 JSON，通过下面的检查再发布。字段路径、状态枚举随案；有决定报告时追加 --decision-report REPORT --sources ORIGINALS，有多份必核事实报告时重复 --facts-report。普通文稿没有这些报告时可直接按合同交付。核读 review 行及尚待人工检查的项目。

    python3 "$S/scripts/check_result.py" /input/case.json /app/output/result.next.json --project manuscript --path-field /main --final-pdf manuscript.pdf --build-record /app/work/final-build/build.json --report /app/work/contract.json --publish-as result.json

[最小运行示例](example/USAGE.md) · [环境与维护](references/use.md) · [交接检查](references/delivery-checks.md)
