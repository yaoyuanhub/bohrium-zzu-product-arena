# citation-sync v1.0

面向第七题「写作04｜参考文献与引用管理」的独立实现。它把候选检索、人工或 Agent 裁定、字段和引用写回、成品复核接成同一条流程。编号引用按成稿读序更新，文末书目同步生成，每次字段改变可回到原件的坐标或记录字段。

## 快速开始

Python 3.10 或以上即可运行核心流程。将本目录作为 Skill 加载，从 [SKILL.md](SKILL.md) 开始。下面的命令在新目录动态生成一份合成示例并执行准备、改稿和复核。

```sh
python -B scripts/example.py --dir ./citesync-example
```

查看 `citesync-example/output/revised.md`、`references.md` 和 `author-review.md`。示例用覆盖组的原件结果修正稿件数字，并从同版刊头修正卷号。该示例仅用于演示。

## 功能与使用边界

- Markdown、纯文本、常规 Word 段落和表格、单参考文献表 JATS、独立 TeX 文件支持结构化写回。未决旧编号按范围保留。复杂 Word 域和多文件 TeX 等需要单独复查。
- 书目可从 CSL JSON、Crossref、BibTeX、RIS、EndNote、RefWorks 与指定 XML 结构导入。纯书目任务可将转换结果回读，与原字段核对。
- 结构化证明可用 CSV、TSV 或 JSON 的完整条件定位。PyMuPDF 可选用于 PDF 表格、坐标和人工核读裁图。论断语义、版本替换和物理页读数由执行者核准。
- 支持常用内置样式。确定要求指定 CSL 时使用案例提供的样式和 Pandoc citeproc。Word 与 TeX 的预览依赖可用渲染器，在结果报告中记录实际的生成或缺失状态。

接口见 [运行决策](references/plan.md)、[字段与论断核对](references/field-workflow.md) 和 [支持格式与依赖](references/formats.md)。源码为本轮按用户规格和公开格式文档编写。外部渲染器、出版材料和官方测试案例未随冻结包分发。

## 冻结源码包

公开仓库第七题目录提供 `citation-sync-v1.0.zip` 和 SHA-256 文件。解压后的入口是根目录的 `SKILL.md`。公开目录内保留的 v4.0 包仅供查阅对应历史版本。
