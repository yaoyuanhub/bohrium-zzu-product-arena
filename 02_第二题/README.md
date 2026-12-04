# 阅读03｜文献翻译 · v1.0.3

paper-translation 将科研论文全文或指定页段译成可回查的双语对照。按冻结的原文位置分批续译，用 TSV 锁定术语和别名，并核对链接、保护项、数值归属与明确的否定关系。独立审计入口支持 JSONL 原译文、TSV 词表和按页按角色覆盖报告。

从 [SKILL.md](SKILL.md) 开始，按[离线示例](examples/README.md)运行。核心流程使用 Python 3.8+ 标准库。PDF 文字层可用 pdftotext 或环境已安装的 PyMuPDF。扫描页、复杂表格和图像公式按原页核对。

郑州大学分站赛第一期第 2 题。[官方题面](https://play.bohrium.com/challenge/product-arena-01-5a9928c1/guide)
