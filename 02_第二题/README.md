# 阅读03｜文献翻译 · v0.2.0

郑州大学分站赛第一期第 2 题，文献阅读赛道。官方题目 ID 为 `product-arena-01-5a9928c1`。

**paper-translation** 帮助 Agent 将科研论文的指定页段译成可回溯的双语对照。每个译段保留原文、页码或行号。核验脚本检查术语、数字与单位、公式、引文和漏段。重复术语按句和出现次数核对，遇到有依据的合译或省略，可记录对应译句和处理理由。[Skill 入口与操作说明](SKILL.md)

## 运行随包示例

在本目录运行以下两条命令，需要 Python 3.8 或更高版本。示例使用随包提供的传感器原文、示意译文和术语表，只依赖 Python 标准库。

```sh
python scripts/read_source.py examples/source.txt work/source.json
python scripts/review.py work/source.json examples/translations.json --glossary examples/glossary.json --out work/review
```

打开 `work/review/bilingual.md` 阅读逐段对照，打开 `work/review/audit.json` 查看核验结果。可把第二段译文中的 `10 ms` 改成 `10 s` 再运行核验，观察单位差异如何定位到该段。[示例说明](examples/README.md)

## 翻译自己的论文

将原始材料、目标语言、页段范围及可选术语表交给加载本 Skill 的 Agent。读取 PDF 文字层时，脚本优先调用 `pdftotext`，也支持已安装的 PyMuPDF。双栏读序、扫描页和图片公式需要对照原页。对无法辨认的部分，保留位置并标明限制；对语义歧义，由 Agent 结合上下文说明译法依据。

[官方题面](https://play.bohrium.com/challenge/product-arena-01-5a9928c1/guide)
