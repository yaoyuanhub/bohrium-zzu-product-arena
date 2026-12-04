# citation-sync · 参考文献与引用管理

当前发布为 **v1.2**。[Skill 入口](v1.2/SKILL.md) · [使用示例](v1.2/examples/usage.md) · [下载冻结 ZIP](citation-sync-v1.2.zip) · [官方题面](https://play.bohrium.com/#challenge/product-arena-03-429cc14d)

按正文证据修订论断并同步参考文献。v1.2 将数值对应到原文里的组别、时间、单位和统计角色，保留文献字段更正前后的值和原件位置。可从正文引文追到原件、文献记录和文末条目。

使用 Python 3.10 或更新版本运行正例或拒绝例，示例目录使用新的路径。

```sh
python -B v1.2/scripts/example.py --dir citation-sync-example
python -B v1.2/scripts/example.py --reject --dir citation-sync-rejection
```

打开示例输出中的 `revised.md`、`references.md` 和 `evidence-index.json`。冻结 ZIP 的 SHA-256 为 `a1e79124abe761349d24f18557fceed6f6a3de6d013c24fb47ae01fafcf5a768`。

历史版本可从 [v4.0](v4.0/SKILL.md) 和 [v1.0](SKILL.md) 进入。
