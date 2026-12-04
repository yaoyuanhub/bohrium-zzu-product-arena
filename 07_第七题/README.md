# citation-sync · 参考文献与引用管理

当前版本为 **v4.0**。[Skill 入口](v4.0/SKILL.md) · [使用说明](v4.0/references/field-workflow.md) · [下载 v4.0 冻结 ZIP](citation-sync-v4.0.zip) · [比赛题面](https://play.bohrium.com/challenge/product-arena-03-429cc14d)

给定稿件、文献库和来源材料，v4 定位原句与引文，合并可确认的重复条目，重排正文和文末书目。字段更正需回到对应出版版本的原记录或刊头。结构化材料可按同一行中的条件核对读数，并保留来源位置。

从本题目录可用 Python 3.10 或更新版本运行离线示例。示例目录须为新路径。

```sh
python -B v4.0/scripts/field_demo.py citation-field-demo
```

冻结 ZIP 的 SHA-256 为 `611477846cdb568c90a79fafbe62dee3e4d8a4996824e588e052530364810cc1`。解压后根目录即为 Skill，完整源码见 [v4.0 目录](v4.0/)。

## 历史版本 v1.0

以下为 Bohrium「写作04｜参考文献与引用管理」的 v1.0 作品。输入为学术稿件、文献库和核验论断所需的原文。Agent 将引文定位到分句，脚本按终稿阅读顺序同步正文、图表注、附录和文末表，并保存每处改动的证据与位置。[Skill 入口](SKILL.md) · [官方题面](https://play.bohrium.com/challenge/product-arena-03-429cc14d)

## 运行示例

从本目录运行以下命令，需要 Python 3.9+、Node.js 和一个新的输出目录。

```sh
python scripts/sync.py examples/plan.json demo-output
```

打开 `demo-output/revised.md` 查看可编辑稿，打开 `demo-output/ledger.json` 核对原文片段、修订位置和归并依据。示例中的旧引文 [8] 会成为 [1]，并恢复原文中的校准条件。[示例说明](examples/usage.md)

支持 GB/T 7714—2015 顺序编码、按照文献语言切换“等”与“et al.”的国标排版以及 APA 7。两篇条目有相同 DOI 而题名或合作者冲突时，工具会保留原键供复核。语义是否支持论断由 Agent 阅读证据判定。[编辑计划字段](references/protocol.md) · [输入适配](references/adapters.md) · [第三方版本与许可](references/dependencies.md)
