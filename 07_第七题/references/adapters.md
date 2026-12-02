# 稿件与来源适配

**现有 DOCX 的最小写回。** 环境有 lxml 时，`python scripts/word_blocks.py 原稿.docx blocks.json` 导出含部件名、段落序位和原文的清单，覆盖正文、表格、页眉页脚、脚注和尾注。对照 ledger 的修订结果填写补丁数组，例如 `[{"part":"word/document.xml","paragraph":3,"before":"结果见文献[8]。","replacements":[{"old":"[8]","new":"<sup>[1]</sup>"}]}]`。同段多处操作放在同一 replacements；复杂场景先在副本上登记正文、表格和注的阅读顺序。运行 `python scripts/word_blocks.py 原稿.docx 终稿.docx --plan patches.json`，再读回终稿检查正文标号与文末表。支持普通段落和现有文末段落的局部修订、跨文字 run 的锚点以及真正的 Word 上标、斜体和粗体。增加或删除文末段落、复杂域及修订模式应使用下述原生编辑路径。预览命令为 `soffice -env:UserInstallation=file:///app/work/lo-profile --headless --convert-to pdf --outdir /app/output /app/output/终稿.docx`，再以 `pdftoppm -f 1 -l 1 -png -r 120 终稿.pdf preview` 检视首页，按需检查含图注和书目的页。环境无渲染器时如实记录。

- Markdown / TXT：保留标题、段落、图注、表注与附录，用实际旧书目块替换；代码块和数组下标内的数字不作引文。原稿有多个同名标题，用上下文或 occurrence 消歧。
- Word：用可用的 python-docx、LibreOffice 或 ZIP/XML 检查段落、表格、文本框、尾注和脚注。按文档阅读顺序生成带 block ID 的工作副本。写回原文档副本的对应 run，保留书签、域、超链接、图片和上下标。Zotero/EndNote 动态域先另存快照；只更新显示文本会造成刷新后回退，必须同步域数据或如实交付可编辑静态引用副本。渲染 PDF/PNG 并检视分页、引用上标和文末表。保留原结构不具备条件时交付有效的编辑稿并明确尚缺格式。不要将扩展名改成 docx 充当 Office 文件。
- LaTeX：检查主文件、include/input 顺序、caption 和附录中的 cite/citep/citet 等。保持原 BibTeX 键别名到规范键的映射，改源文件中的键，使用原先的 biblatex/biber 或 BibTeX 编译链多轮编译；查看 undefined citation 和重复键。Pandoc JSON/统一文本可供证据核查。若运行环境不能编译，交付可编辑源及明确的预览状态。
- PDF 证据：有文本层时用 pdftotext -layout 并按换页符分文件，短引定位到原 PDF 的物理页和印刷页。无文本层时用现有 OCR 并目读图像确认数字和符号；图/表值要核对标题、行列、单位与脚注。不能读取的表登记材料缺口。
- CNKI：先识别实际导出类型，RIS/EndNote/BibTeX 各走原入口。CNKI RefWorks 导出在 libraries 中设置 format 为 refworks，脚本直接映射 RT/A1/T1/JF/YR/VO/IS/SP/DO 并保留记录序位。CAJ-CD 的“作者”“题名”“来源”“年/卷/期/页”字段先核对原编码（UTF-8/GB18030），保存原文及字段行号、原记录键。机构作者用 literal，中文姓名不能随意按空格倒置。执行 `python scripts/library.py 导出文件 --format refworks --ns cnki` 可先查看所有原键与归一结果。
- BibTeX 的宏、复杂 LaTeX 音标、跨记录继承、花括号组织作者及书名大小写保护需要有相应解析器时先展开并复核。普通 importer 只面向可直读条目。无法无损映射的字段保存在原始快照，并在 CSL 工作副本显式纠正。交换格式里的 article-number 要按案例样式核对实际输出，可据出处把电子文章号填入 page 作为定位符。作者缺失和同年歧义按选定样式渲染；不要猜作者、页码或 DOI。
- 多语言：显式标记条目 language，外文译名和原名可保留在源字段。随包 locale 为中文和美式英语，其他地区若任务要求特定术语/排序，使用案例提供的 CSL 或已安装的完整 locale。脚注式样需在原生目标文档中建真实注释并填 noteIndex 和上下文；脚本直接支持行内样式。
