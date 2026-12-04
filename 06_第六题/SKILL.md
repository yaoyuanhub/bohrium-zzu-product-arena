---
name: polish-academic-manuscript
description: 润色、校对或按明确任务翻译中文和英文学术稿件，交付完整可编辑稿、逐句说明和可追溯的术语、数值及论断记录。适用于论文、学位论文、基金和审稿回复中需要保留作者原意和真实来源的编辑任务。
---

# 学术语言润色 v1.0.0

读取任务和实际稿件，先确认编辑范围、目标格式、资料优先级和是否授权纠正事实。交付满足范围的完整可编辑稿、逐句原改对照，以及材料冲突和未决项。纯内容问答按所问范围答复。

## 做出第一份可保存的成稿

1. 在评测中先读 `/input/case.json`、`/input/task.md` 和实物。登记原始 `case_id`、主稿、独立证据、术语表、可用原件定位、目标语言和 `output_contract`。正文内嵌时用 JSON Pointer 记录来源。从原件判断科学对象，语言未指定则各段保留原语，体裁未指定则采用本领域中性书面语。遇到 PDF、OCR 或 Office，按[原件与体裁选择](references/register.md)准备可追溯的工作副本。
2. 以稿件原字节生成候选计划。按[计划接口](references/plan.md)复核句界、软换行、保护块和编辑范围。先处理主谓一致、冠词、时态、指代和实际搭配错误。句子能保持清楚时保留行文，拆句要保留条件、比较对象和引文的作用域。对每行给具体理由，暂未处理的行保留原文并写明待办。术语从任务词表、作者定义或同概念的已确认写法确定，独立摘要和正文分别登记首现范围。
3. 从改句独立读出主体、组别、方向、条件、否定和证据强度，再回去核对原句。将高风险的语义判读及实际短引记入[命题审校](references/claims.md)。重点查“未检出”“未显著”和“等效”、限定语移位、分组数值归属、图表和引文支持对象。硬错误优先修，未经授权的原稿疑误保留并标出实际冲突。
4. 保存可用稿，再跑[三向事实核查](references/facts.md)。用独立底稿比对原稿和成稿中的同一对象、指标、条件与统计口径，跨摘要、正文、图表回扫，含未改句。论文引用和普通科学命题按实物来源人工核查。机械提示逐项修复或写入有据的裁决；开放项给作者足以定位的问题。
5. 按[输出合同](references/contract.md)写入完整主稿、审校记录、原始 `case_id` 和实际字段。正文和证据附件各用合同允许的位置。打开最终文件，按[交付回读](references/review.md)核对范围、行与文件指向。长稿按章节滚动保存可用部分并复扫术语和重复数据。Harbor 参考预算为 64 次模型请求、900 秒；优先保存真实进度，预留最终检查时间。

## UTF-8 文本入口

评测时以 `/skills/weekly-skill/scripts` 为脚本目录，以 `/app/work` 存工作文件、`/app/output` 存最终文件。以下从 Skill 根运行，路径换成本案实际路径。

```sh
python -B scripts/prepare.py manuscript.md work/plan.json --locator "manuscript.md"
# 读原件、填写 plan.json。需要比对底稿时填写 work/facts.json。
python -B scripts/revise.py manuscript.md work/plan.json work/render
python -B scripts/check_facts.py work/facts.json work/render/changes.json evidence work/render/fact-audit.json
# 将合同要求的实际文件放入 output，再写 result.json。
python -B scripts/check_result.py case.json output/result.json --all-properties
```

脚本使用 Python 3.8+ 标准库，离线应用 Agent 已决定的修改。Markdown、纯文本和 LaTeX 保持可编辑文本；原生 Office 格式按任务直接改写真实文件并检查实际预览。脚本告警用于回查，语义等价与来源权限由原件和编辑判断决定。可先跑[自编教学例](examples/usage.md)。
