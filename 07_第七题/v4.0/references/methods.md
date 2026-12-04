# 难例处理与方法来源

| 遇到的材料 | 在 Skill 中的操作 |
|---|---|
| 同段多句、定性结论、跨句群引 | 看整稿的分句与上下文。每个群引成员写明它支持哪一项，缩短原文证据；单独处理仅部分获支持的分句。[CiteWorth](https://github.com/copenlu/cite-worth) · [MultiCite](https://aclanthology.org/2022.naacl-main.137/) · [ALCE](https://aclanthology.org/2023.emnlp-main.398/) |
| 数字相同，研究对象、单位或结局不同 | 查原文的关键条件，在证据中选取能直接支持或反驳的最小片段；数据未报告时标为待核。[SciFact](https://arxiv.org/abs/2004.14974) · [QASPER](https://aclanthology.org/2021.naacl-main.365/) |
| 正文未写精确数字，证据在表格、图和脚注里 | 联合查询术语、数值和表题，检查行、列、单位、表注和旁边的原文。表格不规则时核对 PDF 原页并使用视觉转录。矩形表的索引须与实际交点吻合。[FEVEROUS](https://fever.ai/dataset/feverous.html) · [排名融合](https://cormack.uwaterloo.ca/cormack/cormacksigir09-rrf.pdf) · [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/page.html) |
| 相似条目、多版本和错配 DOI | 对照原件题名、作者、期刊、年份和卷页，分别保留身份和版本关系。若案例允许，可在 prepare 时反复传入 `--registry <Crossref回执.json>` 离线匹配，或用 `--check-doi --doi-limit 12` 查询有限数量的 DOI。外部查找默认关闭。保留输入记录、回执与字段冲突；Crossref 没有返回记录时仍需查其他注册机构或原件。查看输出的 identity-checks.json。全文论断仍须原文证据。[Crossref REST](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) · [Crossref 作品关系](https://www.crossref.org/documentation/schema-library/markup-guide-metadata-segments/relationships/) · [ASySD](https://pmc.ncbi.nlm.nih.gov/articles/PMC10483700/) |
| 同一记录经多种工具导出 | 导出前保留原始记录与字段出处。导出后逐条重新读取核对题名、DOI、作者和编者顺序等字段。复杂期刊指定样式用案例提供的 CSL；图书和章节需核对出版者、版次及编者。[APA 图书](https://apastyle.apa.org/style-grammar-guidelines/references/examples/book-references) · [APA 章节](https://apastyle.apa.org/style-grammar-guidelines/references/examples/edited-book-chapter-references) · [CSL](https://docs.citationstyles.org/en/stable/specification.html) |

处理不同语言的术语、跨学科缩写、复杂 PDF 几何结构及扫描原件时，应优先使用本案语言和原始事实。搜索词、题名匹配、注册元数据及作者自行确认的转录都在输出中标明各自依据。
