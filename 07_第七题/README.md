# citation-sync · 参考文献与引用管理

本目录是 Bohrium「写作04｜参考文献与引用管理」的 v1.0 作品。输入为学术稿件、文献库和核验论断所需的原文。Agent 将引文定位到分句，脚本按终稿阅读顺序同步正文、图表注、附录和文末表，并保存每处改动的证据与位置。[Skill 入口](SKILL.md) · [官方题面](https://play.bohrium.com/challenge/product-arena-03-429cc14d)

## 运行示例

从本目录运行以下命令，需要 Python 3.9+、Node.js 和一个新的输出目录。

```sh
python scripts/sync.py examples/plan.json demo-output
```

打开 `demo-output/revised.md` 查看可编辑稿，打开 `demo-output/ledger.json` 核对原文片段、修订位置和归并依据。示例中的旧引文 [8] 会成为 [1]，并恢复原文中的校准条件。[示例说明](examples/usage.md)

支持 GB/T 7714—2015 顺序编码、按照文献语言切换“等”与“et al.”的国标排版以及 APA 7。两篇条目有相同 DOI 而题名或合作者冲突时，工具会保留原键供复核。语义是否支持论断由 Agent 阅读证据判定。[编辑计划字段](references/protocol.md) · [输入适配](references/adapters.md) · [第三方版本与许可](references/dependencies.md)
