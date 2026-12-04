# citation-sync v1.2

面向第七题「写作04｜参考文献与引用管理」的独立实现。它把候选检索、人工或 Agent 裁定、字段和引用写回、成品复核接成同一条流程。编号引用按成稿读序更新，文末书目同步生成，每次字段改变可回到原件的坐标或记录字段。

## 快速开始

Python 3.10 或以上即可运行核心流程。将本目录作为 Skill 加载，从 [SKILL.md](SKILL.md) 开始。下面的命令在新目录动态生成一份合成示例并执行准备、改稿和复核。

```sh
python -B scripts/example.py --dir ./citesync-example
```

查看 `citesync-example/output/revised.md`、`references.md` 和 `author-review.md`。示例用覆盖组的原件结果修正稿件数字，并从同版刊头修正卷号。该示例仅用于演示。

## 功能与使用边界

- Markdown、纯文本、常规 Word 段落和表格、原生 Word 脚注、单参考文献表 JATS 和独立 TeX 支持结构化写回。完整旧引文经核准可以接管，仍有未决旧号的独立范围保留原表。分节 BibLaTeX 可在安全锚点补书目资源声明。
- 书目可从 CSL JSON、Crossref、BibTeX、RIS、EndNote、RefWorks 与指定 XML 结构导入。纯书目任务可将转换结果回读，与原字段核对。
- 证据校验关联同一个原始分句、记录或单元格的数值、单位、组别、指标和时间。有明确配对的并列组别和时间点分别生成观测。出版关系与同版归并可显式举证并回放。PyMuPDF 可选用于 PDF 表格、坐标和人工核读裁图。科学语义、版本替换和物理页读数由执行者核准。
- `evidence-index.json` 串起实际书目条目、出版字段决定、文内落点、科学观测与原件。`sync.py trace` 先回读核验，再按引文 ID 或文献键查询。
- 支持常用内置样式。确定要求指定 CSL 时使用案例提供的样式和 Pandoc citeproc。Word 与 TeX 的预览依赖可用渲染器，在结果报告中记录实际的生成或缺失状态。

接口见 [运行决策](references/plan.md)、[字段与论断核对](references/field-workflow.md) 和 [支持格式与依赖](references/formats.md)。源码为本轮按用户规格和公开格式文档编写。外部渲染器、出版材料和官方测试案例未随冻结包分发。

## 冻结源码包

本地冻结候选 `citation-sync-v1.2.zip` 解压后的入口位于根目录 `SKILL.md`。同目录的 SHA-256 文件可核对下载或复制结果。
