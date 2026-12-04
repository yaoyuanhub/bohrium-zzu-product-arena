# Paper Trail Notes v3.0

给研究者交付按原文章节排列的笔记、可检索的论文卡和材料问答。每条主要事实写在一份底稿里，报告可回查页码、段落、表格行列和实际短引。

- [Skill 入口](SKILL.md) 适用于 Harbor 和本地 Agent。
- [完整自拟示例](examples/walkthrough.md) 演示从解析前检查点到经复核的 JSON 与 Markdown。
- [字段字典](references/fields.md)、[证据核对](references/evidence.md) 和 [运行与契约](references/runtime.md) 描述底稿、依赖和故障恢复。
- [对照复核方法](references/benchmark.md) 用于在同一份新材料上复测。

在 Skill 入口同级运行以下命令。它用单独的临时目录保留原件、工作区及实际产物。

```sh
python3 examples/run_demo.py
```

需要对真实案例执行时，从 `scripts/notes_flow.py init` 开始。核心使用 Python 标准库。若环境提供 PyMuPDF、Poppler、Tesseract 或 jsonschema，可使用它们处理对应格式或契约。已有的 `source_index.py`、`note_audit.py`、`case_output.py` 和 `pdf_locate.py` 保留旧版命令入口。

PDF 表格布局、OCR 和科学语义需要对照原件。真实案例附件及格式由任务决定。示例原件为自拟材料，随 Skill 提供。本版复用同仓库 v2.0 候选的底稿校验和原子写入逻辑，增加章节、证据、阶段检查点和验收入口。接口细节参考 [PyMuPDF Page API](https://pymupdf.readthedocs.io/en/latest/page.html)、[Python XML 安全](https://docs.python.org/3/library/xml.html#xml-security) 与 [JSON Schema 对象](https://json-schema.org/understanding-json-schema/reference/object)。
