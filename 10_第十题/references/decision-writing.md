# 裁决与成稿复读

5.0.1 在不同文件和页之间分散候选。默认不把材料目录根的 task.md、case.json 或显式 --task 文件当作独立科学来源；输出的 excluded_briefs 列明排除项。--include-brief 可纳入任务自身给出的原始观测。是否足以支持作者的判断仍以原文为准。

手边只有请求时，先读原件并从头写出核心段落；已有底稿时，从作者最可能引用的数字、结论、图和摘要反查。discover 接受 --query（可重复）、--task、--draft 任意组合。默认最多取 12 个问题，每项 3 个候选，--budget 与 --limit 可调。任务和草稿问题交替取样。行号按实际文件从 1 起；PDF 的 page 是从 1 起的物理页。多栏 PDF、扫描页、歧义缩写和跨语言检索均需人或模型直接读页，必要时用原件术语另查。来源相互独立、陈旧版本、补充说明各有作用，排名不代表权威。打开原件看前后段与表头，再决定写作口径。

一条决定聚焦一个能改变读者判断的问题。写 issue、decision、state；用 evidence 列出有冲突时的双方，角色为 supports、qualifies 或 contradicts；用 targets 列出摘要、结果或表格里的最终措辞；用 stale 列出旧措辞。quote 必须是对应文件可定位的原文，允许空白折叠；重复时加长上下文或指定 PDF 页。全稿排残留时 stale 省略 file，查全部 .tex/.ltx；范围很窄时给 file。resolved 指可裁决；bounded 要有 limit 并在正文落实边界；open 表示材料还缺什么。机器只检查位置和变化，无法判断摘要是否真正受来源支持。TeX 宏展开、释义或翻译后的旧说法要单独读稿。

    python3 scripts/manuscript.py discover example/source --draft example/project --query "Cooling reference test" --report work/find.json
    python3 scripts/manuscript.py verify example/decisions.json example/source example/project --report work/checked.json

verify 返回 0 表示列出的定位和排查通过，2 表示待复核，1 表示输入或运行异常。正式发布时将上一步报告、--sources、--project 一起交给 check_result.py，确保发布使用的来源及目标文件仍与决定一致。中途有勘误先修改正文、决定和受影响位置，再执行 verify；可在手记保留上次小结。新增来源可能改变裁决，主动核新材料。
