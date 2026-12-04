---
name: traceable-methods
description: 从已有实验记录、代码、配置、论文和数据新写、改稿或复核论文方法与实验章节。交付可编辑稿、可回查证据，以及会影响结论或复现的作者待核项。
---

# Traceable Methods v1.1

1. **锁定契约。** 先读原 case_id、output_contract、任务动作、证据范围、语言、改稿边界和文件格式，登记每项落点。局部编辑保护范围外文字、编号、公式和引文。任务示意值不进入事实底稿。明确标作科研原件的内嵌内容可按确切 JSON 路径引用。
2. **由目标找原件。** 从正式表、图或签核登记查真正生成它的运行，再回看实际参数、阶段、对象、版本和分析集。证据支撑主线时先写可编辑正文及诚实的部分清单。材料或工具失效时交付有依据的段落。
3. **从任务追成稿。** 按六要素把适用要求落实到段落或表项。用工作账本连接任务、成稿、原件与缺口。句式用于安排信息。正文使用自然科研语言，作者待核项给最小补件。
4. **从稿件追原件。** 逐句核对关键量值、表格和译文。从一条脚注、勘误、排除或单位回查所有依赖，改动同步到实际字段与稿件。打开编辑件及真实预览，按八项交付清单对照原契约。

| 遇到的任务 | 查阅 |
| --- | --- |
| 写方法正文、六要素、参数表、作者待核项 | [工作流](references/workflow.md)、[中英骨架与步骤句式](references/drafting.md)、[裁决](references/decisions.md) |
| 数字、单位、PDF、图表、配置、同值不同运行 | [源定位](references/sources.md)、[运行归属](references/attribution.md) |
| 局部改稿、期刊体裁、双语、勘误 | [编辑](references/editorial.md) |
| 结果字段、账本与交付回读 | [原契约](references/contract.md)、[八项核验](references/verification.md)、[工具](references/tool.md) |
| 材料、工具或渲染受阻 | [失败与部分交付](references/failures.md) |

Harbor 下读取 /input/case.json、task.md 和 environment/resources.yaml。相对环境资源以该清单所在目录为基准。用 /app/work 暂存，向 /app/output 写实际文件和 result.json。安装路径为 /skills/weekly-skill，脚本可传绝对路径从任何当前目录调用。64 次请求、900 秒、单次 16,384 tokens 的预算内优先成稿。需要 Office、图形或幻灯片时，使用环境声明的原生工具构建可编辑件和真实 PDF/PNG 预览并回看。执行或取证失败时保存仍有依据的部分，分别标注不可读、权限、缺件、不确定和工具失败。工作区的早期清单先引用已存在文件。续跑时记录运行标识，核对原件版本与成稿后再继续。

[用法与合成示例](README.md)
