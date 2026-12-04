# 阅读03｜文献翻译 · v1.0.0

paper-translation 帮助 Agent 将论文全文或指定页段译成可回查的双语对照。JSONL 原文与译文台账共用冻结段号及结构化定位。TSV 词表锁定术语 ID、缩写和废弃译名。分批支持续译和返修，核验报告提供逐页逐角色覆盖及字节指纹。

从 [SKILL.md](SKILL.md) 开始，按[离线示例](examples/README.md)用 Python 3.8+ 运行。PDF 文字层需要 pdftotext 或已安装的 PyMuPDF。扫描页、复杂表格和图像公式需对照原页。交付按实际输出契约。

郑州大学分站赛第一期第 2 题。[官方题面](https://play.bohrium.com/challenge/product-arena-01-5a9928c1/guide)
