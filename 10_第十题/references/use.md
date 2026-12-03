# 调用、依赖与维护 · 5.0.1

V5 的离线材料检索与定位用标准库。PDF 文本优先用已安装的 PyMuPDF（fitz），回退到 PATH 的 pdftotext；图像页需按原件读图或另用可用 OCR。源文件用 UTF-8；不支持的文件会列在 unreadable。无需在线模型、数据库或下载组件。新增检索和核验方法见[决定记录](decision-writing.md)，最小数据见 example/decisions.json。适合源码和原件可用的写作；无法自动判定引文蕴含、来源权威或跨语言等价。方法参考 [SciFact](https://aclanthology.org/2020.emnlp-main.609/)、[RARR](https://aclanthology.org/2023.acl-long.910/) 和 [ALCE](https://aclanthology.org/2023.emnlp-main.398/)。

将 UTF-8 Skill 目录按原结构安装；Harbor 的入口为 /skills/weekly-skill/SKILL.md，在 /app/work 工作、/app/output 交付。普通环境可从任意工作目录用 Python 3.8+ 调用 scripts 下各入口的 --help。Python 脚本使用标准库；JSON Schema 完整校验使用可选 jsonschema，PDF 结构检查使用可选 pdfinfo。编译使用案例指定并实际可用的 TeX 发行版、文献后端、宏包、字体与图件。参考资料只供开发和维护，正式运行使用本包与案例提供的工具资源。

按 SKILL.md 调用并从 example/USAGE.md 跑通最小示例。新增某个模板约束时把触发、材料证据、原生配方、修复与可见结果补到对应 references 页；更改命令行选项时同步示例。维护者可单用 inspect、构建、数值定位及交付检查。输入宏依赖运行时展开、旧编码、冻结书目、复杂图件预处理、字体许可受限等情况须把已核与待核范围写清。判断增益使用组织方固定案例及原生轨迹，示例只说明接口。

## 开发依据

- 官方题面及运行合同规范。[第 10 题](https://play.bohrium.com/challenge/product-arena-07-865de7e4)
- 局部编辑、科研事实与引文。[英文 LaTeX 编辑](https://github.com/bahayonghang/academic-writing-skills/blob/main/academic-writing-skills/latex-paper-en/SKILL.md) · [中文学位稿](https://github.com/bahayonghang/academic-writing-skills/blob/main/academic-writing-skills/latex-thesis-zh/SKILL.md) · [科学写作](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/scientific-writing/SKILL.md) · [引用管理](https://github.com/K-Dense-AI/scientific-agent-skills/blob/main/skills/citation-management/SKILL.md)
- 数学、表格及构建范式。[数学写作](https://github.com/amelieloher/math-paper-skills/blob/main/skills/latex-math-writing/SKILL.md) · [科研图表](https://github.com/DELONG-L/Academic-Paper-Skills/blob/main/paper-figures-tables/SKILL.md) · [论文构建](https://github.com/microsoft/discovery/blob/main/skills/build-research-paper/SKILL.md) · [多引擎构建](https://github.com/ndpvt-web/latex-document-skill/blob/main/SKILL.md)
- 对象核验与工程难点。[TeXpert](https://aclanthology.org/2025.sdp-1.2/) · [SciTab](https://aclanthology.org/2023.emnlp-main.483/) · [ARIES](https://aclanthology.org/2024.acl-long.377/) · [GriTS](https://arxiv.org/abs/2203.12555) · [数学上下文](https://www.nist.gov/publications/improving-representation-and-conversion-mathematical-formulae-considering-their-0) · [LaTeX 类与宏包](https://www.latex-project.org/help/documentation/clsguide.pdf) · [latexmk](https://ctan.org/pkg/latexmk) · [longtable](https://ctan.org/pkg/longtable)

本目录的新增脚本和指令据上述方法自行实现。维护时若纳入第三方文件，记录其来源版本、许可及必要署名。
