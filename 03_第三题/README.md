# 阅读10｜文献总结与结构化笔记

郑州大学分站赛第三题参赛作品，版本 v1.0。给 Agent 一篇论文和阅读任务，生成按原章节组织的笔记、论文卡与术语索引。每条主要发现保留原文位置、成立条件和待核事项。

- [Skill 入口与完整用法](SKILL.md)
- [可运行的最小示例](examples/walkthrough.md)
- [字段与证据格式](references/format.md)
- [独立复核方法](references/benchmark.md)

文本与 HTML 工作流使用 Python 3.8+ 标准库。PDF 优先调用 Poppler 的 pdftotext，环境提供 PyMuPDF 时可回退读取。
