# 写作02｜学术语言润色

本作品供研究者和编辑 Agent 润色学术稿件。它从同一份逐句编辑记录生成可编辑正文和修改说明，并帮助作者核对数值对应的实验组、引文支持的分句，以及结论适用的条件。版本为 v1.0.0。

## 从一个段落开始

将本目录交给能读写文件的 Agent，请它依照 [Skill 入口](SKILL.md) 润色你的稿件，并说明目标语言、受众和体裁。已有术语表、字数限制或需要保留的 LaTeX 片段，可随稿一并提供。

在本目录运行下列命令即可重放教学示例。脚本只使用 Python 3.8 及以上版本的标准库。

```sh
python scripts/revise.py examples/source.txt examples/plan.json work/demo
```

打开 `work/demo/polished.txt` 查看英文成稿。`review.md` 列出逐句理由，`changes.json` 保存源句位置，`audit.json` 记录数值、术语和限定语的核查提示。示例中将复数主语 signals 的谓语由 was 改为 were，并保留采样频率、图号和 may reflect 的推断强度。[完整调用示例](examples/usage.md)

## 用于自己的稿件

先通过 `scripts/prepare.py` 从原稿生成候选句，再由编辑者逐句填写决定。候选句界需要人工或 Agent 检查。跨学科使用时，可按稿件指定术语和语体替换规则。涉及否定范围、比较对象与引文归属时，仍应逐句对照原稿。[规则格式](references/rules.md) · [编辑手册](references/editing.md) · [同题核对表](references/review.md)
