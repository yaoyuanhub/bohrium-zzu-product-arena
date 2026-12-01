# 最小调用示例

这是作者自拟的传感器翻译示例，源文、示意译文和术语表可一并阅读。示例旨在演示接口。三个原文块分别覆盖否定与不确定性、组别与单位对应、带限定条件的公式。实际运行时 Agent 针对新原文生成译文和术语表。

从包含 `SKILL.md` 的目录操作。Python 命令在 Windows 通常为 `python`，在评测镜像中通常为 `python3`，以上述环境实际可用的命令为准。运行本例只需 Python 标准库。实际 PDF 抽取使用 pdftotext 或环境中已有的 PyMuPDF。

```sh
python scripts/read_source.py examples/source.txt work/source.json
python scripts/review.py work/source.json examples/translations.json --glossary examples/glossary.json --out work/review
```

`work/source.json` 是独立原文清单；翻译新材料时先核对读序、范围和定位。生成的 `work/review/bilingual.md` 给读者看，`work/review/audit.json` 给 Agent 按段核查。示例第一段的预期输出是“在 25 °C 下，参考传感器未检测到暗电流增加 [4]。这一观察结果仍无法排除幅度更小的变化。”原文位置是 `source.txt, lines 1-1`。将示例第二段的一处 `10 ms` 改为 `10 s` 会触发该段的 `quantity_unit` 差异。若把完整的 5 ms 和 10 ms 互换，两组各自会出现一条 `group_quantity` 差异；调换整个分句的顺序但保留组值配对则仍可通过。核验无待查项时退出码为 0，有待查项时为 1，输入格式或文件读写失败时为 2。

**维护**：新术语和特殊义项通过案例术语表维护。在来源、译文约定或目标语言变化时复查别名与证据。工具列出的字面差异需要回到具体页段解释；即使没有差异，仍应复核语义和组别。
