# 格式、依赖与维护

## 输入与输出边界

| 形式 | 可直接执行的操作 | 遇到复杂输入时 |
|---|---|---|
| Markdown、纯文本 | 精确定位、群引、章节独立编号、文末同步、脚注 ID 和定义 | 普通链接、代码示例、公式编号需按语境区分。脚注模式产出 Markdown 定义，纯文本读者需要明确接受这一表现形式 |
| DOCX | 读取正文、表格段落、页眉页脚、脚注和尾注；跨普通 run 替换，保留未改 run 样式；写入真正的上标；整段文末表可扩展为多段 | 域代码、绘图、修订、超链接段落保留原状并报位置。页眉、脚注等的阅读顺序应按正文锚点核对，脚本的部件排列不能代替跨部件的视觉阅读顺序。复杂跨段失败时提供拟改文本并保留原 DOCX |
| JATS XML | 保存未修改标记，生成 `xref ref-type="bibr"`、多目标 `rid`、文末 `ref`，检查空悬与未引用目标 | 给正文精确的原始 XML 锚点。图号、公式编号保持其原有交叉引用。默认生成无前缀 JATS 子元素；带前缀或有特定 DTD、要求 element-citation 细分字段的案例需按原模式调整后验证 |
| LaTeX | 写原生 `\cite`、`\bibitem`，保护 `\label` 与 `\ref`；识别 biblatex 工程并写 `citation-sync.bib` 及 `\addbibresource` | 内置读序只覆盖当前主文件。单文献表用 LaTeX 构建两次，biblatex 一般需 LaTeX、Biber、LaTeX 两次。多文件、局部编号、特殊宏和出版社样式按原工程复核 |
| CSL JSON、Crossref 记录、BibTeX、RIS、EndNote tagged、CNKI RefWorks | 统一为带来源键的 CSL JSON。支持常见 BibTeX 字符串、拼接、嵌套花括号，RIS 续行，机构作者与逐字段来源 | `crossref` 继承、复杂姓名粒子、非标准导出或乱码应先规范化并保留原字段对照。用 `format:"cnki"` 或 `"enw"` 指定带非标准后缀的文件 |
| 源 PDF | 用 `pdftotext -layout` 保留页边界；可同时使用实际 PDF、原始 XML 或文字转录 | 扫描页需 OCR 或直接看图。编织式双栏、合并单元格、上下限符号、显著性星号和脚注回到原页核对 |

## 目标规范

`gb2015`、`numeric`、`superscript` 使用顺序编码，压缩至少三个连续号，支持带页码的群引。`apa7` 提供常见期刊条目、作者—年、同年同作者后缀、参考文献排序与页码。`footnote` 将每处脚注和对应文献表联动。内置映射重点是常见期刊记录。举例来说，GB 期刊由著者、题名、类型、刊名、年份、卷期、页码或文章号以及 DOI 组成。APA 期刊保留期刊名与卷号的斜体。书籍章节、学位论文、网页、数据集等类型保留字段并触发格式复核。

案例提供特定期刊或 CSL 样式，且环境中已有 Pandoc 2.11+ 时，在计划中填 `csl` 路径。脚本为每个作用域单独调用 `pandoc --citeproc`，取回实际生成的引文和书目。请优先使用组织方或期刊提供的对应版本。外部处理器的特殊脚注节点、定制布局、标点和本地化仍可能需要原生编辑；不支持的节点会报告错误。未安装 Pandoc 时，属于内置范围的案例可明确选用相应配置；对精确自定义规范，应保留可用成果并标注复核。Skill 包中只存放 Python 源文件和 Markdown 说明。

## 依赖与复用

- 核心命令、文本处理、库转换、编号和证据验证使用 Python 3.10+ 标准库。运行时无联网要求。
- 原生 DOCX 写回使用 Python `lxml`。Office PDF 优先使用已安装的 LibreOffice；Windows 另支持安装了桌面 Word 和 `pywin32` 的环境。渲染限时，失败会在结构化结果中报告。PDF 提取和可选的页内域错误检查使用 Poppler `pdftotext`。
- 原始 PDF 无法通过 Poppler 读取时，已安装的 PyMuPDF 可提供逐页文字，并支持矩形表的按坐标提取和裁图。活动域在预览中显示“错误！未找到引用源”等提示时，账本记录页码和错误原文。
- 源文件和计划按 UTF-8 读取，其他文献导出编码用库配置声明。输入与工作、输出使用独立目录。同一输出目录由进程锁保护。同一输入与计划在同一环境应得到相同引用顺序和证据指向。Office PDF 自身可能记录导出时间。
- 源规范可用于维护： [CSL 规范](https://docs.citationstyles.org/en/stable/specification.html)、[Pandoc 引用处理](https://pandoc.org/MANUAL.html#citations)、[JATS 文献交叉引用](https://jats.nlm.nih.gov/publishing/tag-library/1.4/element/xref.html)、[W3C 文本锚点](https://www.w3.org/TR/annotation-model/#text-quote-selector)、[biblatex](https://ctan.org/pkg/biblatex)、[Crossref 文献关系](https://www.crossref.org/documentation/schema-library/markup-guide-metadata-segments/relationships/)。升级时重点复核同年同作者、跨版本、局部文献表和含域 DOCX。

