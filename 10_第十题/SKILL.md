---
name: tex-evidence-build
description: Draft, revise, bilingual-edit and migrate research LaTeX from actual protocols, tables, manuscripts and source pages. Use for signed scientific corrections, source-preserving snippets, journal-template adaptation, real LaTeX compilation, or delivery that must bind editable sources to the verified PDF.
---

# 科研 LaTeX 写作与编译

在比赛环境从 `/skills/weekly-skill` 加载资源，先读 `/input` 下的 `case.json`、`task.md` 和当前任务所需的 `environment/resources.yaml`。清单中的相对路径从清单目录解析。逐项记受众、披露范围、语言、模板、成品名称和验收动作。在比赛环境把临时记录放到 `/app/work`，按合同把可编辑文件、所需校样和真实 `result.json` 写入 `/app/output`。保留原 `case_id`、字段、类型和状态枚举。按 900 秒和 64 次请求的预算调度，尽早保存可用源码或片段。

## 先做一项能读或能编的成果

- **新短稿或复现简报**。先写一段可按原件复核的结果或操作。在首次出现处交代对象、输入、条件和指标定义，写出可重复步骤及影响解释的限制。打开成品检查不熟悉背景的读者能否依据正文做事。
- **片段、双语校对或局部修订**。定位插入点与宿主约定，保留原节层级、术语、组别、符号、引文语义和文本声音。逐段对读双方的否定、限定、单位和强度。只收片段的案例，把临时编译宿主留在工作区。
- **签发勘误**。打开权威指令和原始记录，先确定组、时点、纳入条件和指标，再沿摘要、表、公式、结果、图注、译文与结论更新。百分比、百分点和相对变化各按其定义。一次事件对应多条记录时，分别确认总量和分母应如何修订。
- **多受众成稿**。从同一事实口径分别写。实验室稿交代复现参数、排除和局限。现场稿给出观察适用条件、披露范围和外推边界。分别打开每份稿与校样。
- **已有工程、指定模板或编译失败**。先在隔离树实编实际入口。按模板锁定主文件、cwd、引擎和原配方。读取首个能回到源位置的原因，每次修一组相关问题后重编。高风险数学、表格、引用和索引回到最终页核读。

## 需要时选择检查

| 遇到的问题 | 方法入口 |
|---|---|
| 原件冲突、页码难找、扫描 PDF 或长双语稿 | [原件与改稿](references/evidence.md) 的 extract、discover、verify、audit-edits |
| 多层表头、存在多个实验组或需要跨稿复算 | [范围、表格与数值](references/facts.md) 的 scope_table 和 check_facts |
| 模板、宏包、字体、后端、收敛或持续警告 | [真实构建](references/build.md) 的 inspect、audit、build |
| 标签存在但可能指错表、公式或书目 | [对象与书目](references/bindings.md) 的 bindings 和 baseline |
| 版面、片段、多稿或结果原子交接 | [最终页与合同](references/delivery.md) 的 pdf_witness 和 check_result |
| 运行时工具发现与缺件处理 | [运行环境](references/runtime.md) |

先保存可以使用的正文或源码，再按风险选择机械检查。使用环境已有工具时保留其真实记录。定位失败时查看原件、权限和环境原因，接着调整路径或保存仍可交的成果。时间有限时给末轮构建与实物检查留出预算。

交付前逐份从最终目录打开编辑稿与真实 PDF，核数值、方向、版式、引用对象及模板要求。用结果合同记录实际路径、来源、改动和限制。关键事实、对象绑定或源稿–PDF 配对有冲突时先修；允许部分完成的案例写明缺项、影响、已验范围与恢复步骤。
