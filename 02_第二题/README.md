# 阅读03｜文献翻译 · v1.0.0

paper-translation 帮助 Agent 将科研论文全文或指定页段译成可回查的双语对照。每段关联实际原文和位置。批次可续译、返修并重跑术语核验。审计会定位已知的保护项、术语、数值单位、组别归属、引文、公式和链接差异。

从 [SKILL.md](SKILL.md) 开始，按[离线示例](examples/README.md)用 Python 3.8+ 运行标准库工作流。实际翻译由 Agent 根据原文和任务要求完成。PDF 文本层需要 pdftotext 或已安装的 PyMuPDF，扫描页、复杂表格和图片公式需对照原页。输出格式以实际案例契约为准。

郑州大学分站赛第一期第 2 题，文献阅读赛道。[官方题面](https://play.bohrium.com/challenge/product-arena-01-5a9928c1/guide)
