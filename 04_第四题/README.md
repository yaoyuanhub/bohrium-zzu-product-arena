# nanopub-evidence v1.0

从科研材料逐问作答、抽取原子断言或核验给定主张。以同一份证据底账生成任务要求的 JSON，并按需交付 CSV、JSONL、TriG、N-Quads 或 JSON-LD。

1. 从 [SKILL.md](SKILL.md) 按任务运行 `load`、`read` 和 `build`。
2. 用 [字段字典](references/fields.md) 写断言、回答和来源元数据。遇单位、勘误或数值冲突，按 [工作流程](references/workflow.md) 回原件核对。
3. 用 [示例](examples/README.md) 在独立目录运行 20 条教学断言。用 [操作手册](references/operations.md) 查询低层命令、可选依赖与复核方法。

运行需要 Python 3.9 或以上。基础文本、结构化数据和 N-Quads/TriG 不需要第三方 Python 包。PDF 优先使用工作环境中的 pdftotext，失败时回退 pypdf。完整 JSON Schema 检查依赖 jsonschema，JSON-LD 和独立的 RDF 重解析依赖 RDFLib。

结构参考 [Nanopublication Guidelines](https://nanopub.net/docs/guidelines/)、[W3C RDF 1.1 TriG](https://www.w3.org/TR/trig/)、[W3C RDF 1.1 N-Quads](https://www.w3.org/TR/n-quads/)、[W3C Web Annotation Data Model](https://www.w3.org/TR/annotation-model/) 和 [RFC 6901](https://www.rfc-editor.org/rfc/rfc6901)。导出的数据集使用本地 URN，无需连接外部服务。
