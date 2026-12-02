# 离线运行与资源来源

citation-sync v1.0 的 Python 脚本只用标准库，CSL 排版用 Node 内置模块。已验证 Python 3.11.7 与 Node 20.12.2。把整份目录解压后直接执行，无 npm、pip、登录或网络请求。helpers 使用 UTF-8；Windows 可运行 python -X utf8。能读取 UTF-8 的文本编辑器可打开全部成品。

|随包内容|版本或来源|
|---|---|
|vendor/citeproc-1.src 至 citeproc-3.src|Frank Bennett，citeproc-js，npm 包 citeproc 2.4.63。三份按行切片顺序拼接即未改动的上游 CommonJS 源码，合并 SHA-256 为 55abba1a8b8b48c14323fd053f9646013b4b7a0c977938064ecf5195a502b9f1。上游 npm 版本与源码内 PROCESSOR_VERSION 字符串不同。来源 https://cdn.jsdelivr.net/npm/citeproc@2.4.63/citeproc_commonjs.js 。|
|vendor/citeproc.js|本作品的 Node 装载器，只拼接并执行随包的固定来源文件；不执行稿件或计划内的代码。|
|许可|上游源码头部声明 CPAL 1.0 或 AGPL 3.0 及后续版本，详见随包许可全文和原始头注。package-metadata.json 原样保留 npm 描述。|
|styles/apa.csl|CSL 样式库的 APA 第 7 版，文件内 updated 为 2026-10-02。来源 https://www.zotero.org/styles/apa 。|
|styles/gb2015.csl|CSL 样式库的 GB/T 7714—2015 中文顺序编码版，updated 为 2024-09-18。来源 https://www.zotero.org/styles/china-national-standard-gb-t-7714-2015-numeric 。|
|styles/locales-en-US.xml、locales-zh-CN.xml|CSL 官方 locale 快照，来自 https://github.com/citation-style-language/locales 。样式及语言文件保留原作者、贡献者、版本和 CC BY-SA 3.0 声明。|

非标准作者列表、题名内 LaTeX、文字方向、超长字段、非中英文 locale、带继承的 CSL dependent style 或定制期刊标点，均需结合案例样式样例复核。数字制标签由选定样式决定。要求方括号平排或真正 Word 上标时，在最终文档适配层按规范写入，保留同一键映射与书目顺序。

DOCX 局部补丁工具可选用 lxml，命令行和局限见 adapters.md；Office 的渲染另需环境提供的 LibreOffice，核心引用流程无此依赖。gb2015-bilingual 会在内存中开启上游预留的英文布局，原始 CSL 文件保持其下载时的内容。

升级处理器或样式时：重新验证同作者同年 a/b 的回溯更新、群引压缩、先后调序、中文作者/机构、DOI、文章编号、期刊及书章节。更新资源指纹和版本记录。
