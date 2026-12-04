---
name: paper-translation
description: 翻译科研论文全文或指定页段，生成可回查的双语对照，统一专业术语，并核验已有译稿的术语、数值、公式、引文和证据定位。
---

# 科研文献翻译

先读实际任务、原始案例及它们指向的原件。确定语向、页段、给定词表、是否修订既有译稿、附件格式和原始输出合同。Bohrium 中从 /input/case.json 和实际 task.md 开始，读取 environment/resources.yaml 时以其所在目录解析相对路径。以原件确定标题、学科和事实。在 /app/work 保存中间状态，在 /app/output 交付 result.json 和任务明确要求的真实附件。安装目录通常是 /skills/weekly-skill。其他环境使用实际 Skill 路径和本地工作目录。

1. 建立原文清单。先运行 read_source.py，再对照原件核定范围、读序和锚点。检查 PDF 首末页及可疑版面，保留物理页与印刷页标。仅在页尾与页首的句义及排版确实连续时合并跨页段，记录两页及两处锚点。给标题、题注、公式、表头和脚注各自可复用的 ID；表格核对列名、单位、数值归属和脚注。扫描页、图像公式及缺页的处理见[工作流](references/workflow.md)。
2. 冻结清单与词表。按真实 output_contract 使用默认映射或写明字段路径、状态、段字段映射和任务专有值。给任务规定的译名优先权。词义随段落变化时限定 ID。保留认可过的译稿。为 DOI、URL、符号和需要照录的值加上保护项。
3. 分批翻译。读取 next 返回的相邻上下文和适用术语，按原 ID 写入一份 JSON 数组，再调用 apply。核对指代、比较基准、否定作用域、因果强度、条件、显著性、数字与单位。关系调序后回查数据和组名，公式、引文和编号须能追到原件。将解释写入备注，将无法确认的内容标在实际位置。
4. 回看 alignment.jsonl、bilingual.md、audit.json 和 contract-check.json，修正段落或为合理的术语合并、省略和调序提供逐次证据。并列多组数据、图片内事实和结论条件由 Agent 逐项读回。长任务按实测用量推进。竞赛合同提供 64 次请求、900 秒、每次含推理 16,384 tokens；约用到三分之二时间或四分之三请求额度时优先补必译段和必填字段。
5. 核对所有必译段、关系、状态、字段类型、来源和不确定性。任务要求可编辑文件时制作实际文件，带上按题面渲染并检查的 PDF 或 PNG 预览，将真实文件名写入契约要求的位置。读回现有文件后运行 finish --confirmed。遇到缺页或格式限制时保存已核对的部分及原因，核对当前 result.json 对应的版本。

```sh
python "$SKILL/scripts/read_source.py" SOURCE INVENTORY
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT start --case CASE --inventory INVENTORY --glossary TERMS
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT next --size 6
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT apply BATCH
python "$SKILL/scripts/workflow.py" --work WORK --output OUTPUT finish --confirmed
```

将示例变量和大写占位符换成真实路径；词表可选。遇到中断时从同一 WORK 的 checkpoint.json 继续，使用 refresh 重建派生文件。契约校验失败时读取工作目录的候选和检查报告，交付目录保留最后一份有效结果。已有译稿也可调用独立 review.py。用[离线示例](examples/README.md)复现最短流程。
