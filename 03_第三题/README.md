# Paper Trail Notes v3.3

给研究者交付按原文章节排列的笔记、可检索的论文卡和材料问答。独立问题清单先于阅读底稿建立。每条主要事实写入一份共享底稿，再生成 JSON、Markdown 和带证据 ID 的知识点 TSV。

- [Skill 入口](SKILL.md) 适用于 Harbor 和本地 Agent。
- [完整自拟示例](examples/walkthrough.md) 演示从解析前检查点到经复核的 JSON 与 Markdown。
- [字段字典](references/fields.md)、[证据核对](references/evidence.md) 和 [运行与契约](references/runtime.md) 描述底稿、依赖和故障恢复。
- [限时解析与独立核验](references/deep-reading.md) 提供 PDF 检查点、回导、批量标框、底稿修复和独立契约检查命令。
- [对照复核方法](references/benchmark.md) 用于在同一份新材料上复测。

在 Skill 入口同级运行以下命令。它用单独的临时目录保留原件、工作区及实际产物。

```sh
python3 examples/run_demo.py
```

需要对真实案例执行时，从 `scripts/notes_flow.py init` 开始。核心使用 Python 标准库。若环境提供 PyMuPDF、Poppler、Tesseract 或 jsonschema，可使用它们处理对应格式或契约。已有的 `source_index.py`、`note_audit.py`、`case_output.py` 和 `pdf_locate.py` 保留旧版命令入口。

换成实际路径后可按需运行下列命令。节、页与证据 ID 从 `index --brief`、索引或实际答复获取。

```sh
python3 scripts/notes_flow.py index --case "$C" --work "$W" --brief
python3 scripts/notes_flow.py anchor --work "$W" --id "$EVIDENCE_ID" --context 1
python3 scripts/notes_flow.py export-reading --work "$W" --section "$SECTION_ID" --out "$W/section.md"
python3 scripts/notes_flow.py terms --work "$W" --limit 20
python3 scripts/notes_flow.py visual --work "$W" --document "$DOC_ID" --page "$PAGE" --overlay
```

见 [证据导航与 PDF](references/navigation.md) 和 [运行与契约](references/runtime.md)。OCR 可调用已安装的 Tesseract，或使用 PyMuPDF 的内置引擎与本地训练数据。PDF 表格布局、OCR 和科学语义均须按需回到原件。依赖资料见 [PyMuPDF Page API](https://pymupdf.readthedocs.io/en/latest/page.html)、[Tesseract](https://tesseract-ocr.github.io/tessdoc/Installation.html) 与 [JSON Schema](https://json-schema.org/understanding-json-schema/reference/object)。
