# 编辑计划和判据

计划与工作文本均使用 UTF-8。所有输入路径相对 plan.json，也可指定实际绝对路径。结果字符偏移以 Python Unicode 码点计，从零起、右端不含；文本按 UTF-8 BOM 兼容读取，换行归一成 LF。原始文件字节 SHA-256 另存，足以识别不同快照。脚本只定位已提出的引用和证据，语义阅读由运行它的 Agent 完成。

|计划字段|填写与核对方法|
|---|---|
|draft, libraries|draft 是保留旧标记和旧文末表的稿件。库数组逐项填 ns、file，可选 encoding、format（json/bib/ris/enw）。键为 ns/原键，无键时用源记录序位，从 1 开始。两个导出库的同名键分别处理。优先把完整权威库列在前面。|
|style, style_file, heading|gb2015、gb2015-bilingual 或 apa。出版社要求英文多作者用 et al.、中文用“等”时，采用 gb2015-bilingual 并按原始记录给 language（如 en、zh-CN）；它启用原始 CSL 中的可选英文布局。可选自带独立 CSL 样式路径，标题按稿件语言设置。中文与英文作者以结构化姓名给入。|
|sources|每个引用键对应允许引用的实际证据文本文件列表。先打开原始材料确认 DOI、题名、作者和版本，再登记。含多篇文章的合集应拆出有页码的单篇证据副本。仅有书目信息时记录 identity-only。|
|corrections|每项 key、field、before、after、proof。before 使用导入后的 CSL 值；缺失为 null。检查题名、作者顺序、文种、卷期、页/文章号与正式年份。出版社作者序列优先于转录顺序。勿将 online-first 年无条件改成纸本年。|
|merges|每项 keep、other、reason 和 proof。same-work 表示确证同一作品/同一版，version-selected 表示任务要求选定有明确关系的版本，保留两个原键。脚本不会把旧版本字段填进新版本。标题变体可凭出版社双语标识或权威记录合并。标题相同、作者相同、年份接近均不足以证明版本等价。|
|edits|每项 old 为唯一的原文片段，new 为替代文字，location 为章节/图注等，reason 为变更缘由。重复原句加 occurrence（1 起）并检查上下文。一个编辑点只含一个引用位置，可挂多篇文献；把复合句分成互不重叠的分句补丁。删除仅去掉错引并注明理由，需保留原说法时添加审稿标记。|
|edits[].links|插引时 new 含一个 {{cite}}；links 每条含 key、basis、why、proof。direct 需证据直接支持限定后的论断。indirect 只能支持明确标作间接推论的文本，identity-only 仅在任务要求保留原引待核时使用并标在稿中。支持 CSL 引页 locator、label（page/chapter 等）、prefix、suffix、suppress-author 等。不能支撑的文献从该引用位置撤下并记入 review。|
|proof|file、quote、locator，必要时 occurrence。quote 是证据文件中可逐字复查的非空片段；locator 给原页/章节或原数据库字段。来源核验与语义理由须写在不同字段。|
|bibliography|稿件已有旧文末列表时，把含标题的完整旧块作为 old；按原位置替换，保留后续附录等内容。无旧文末表时省略，此时新书目追加在最后。|
|review, literal_offsets|review 是待核条目数组，写明位置、疑点、原因、建议核对的材料。literal_offsets 可豁免逐处确认的数组下标/数学标记等，给出它在原稿中的字符起点并记下理由。|

**归并顺序。** 应用有证据的字段修正和人工归并后，才检查规范化 DOI（去 URL 前缀，统一大小写）。同 DOI 组的标题、第一作者、年、类型、期刊、卷或页出现冲突就列为问题，保留两条供来源复核。兼容字段只补空值；同名异 DOI 列候选。须进一步检查作者全序、撤稿/更正、版本关系、数据库转录差异。多个不同 DOI 可标关联而保持独立。对无 DOI 文献用完整题名、作者、年、来源、卷页/ISBN 识别；必须保留原库记录或出版物证据后显式归并。

**从证据回到成品。** ledger.citations 同时给出原稿/终稿字符范围、模板、实排文字、每个原键与规范键、证据片段和定位。ledger.origins 把键映回具体导出记录；field_sources 标明选择的字段来自哪条记录或哪处权威更正；decisions 保留归并理由；bibliography 保留带字体信息的 CSL HTML 和键。uncited 是终稿没有使用的库记录，按任务要求决定是否另附推荐阅读。changes.diff 保留逐行差异。

**异常恢复。** 锚点含糊、证据短引找不到、补丁交叠、损坏输入会返回非零和 failure.json。保留已核对的部分，在新工作目录重新运行；不能修复的条目从已完成部分隔离，写明原因。题录存在但无法读取全文为“正文证据不足”；DOI 不通须分别记录拼写疑点、网络失败或无返回，不直接定性为虚构。部分稿件改完后就先交付草稿和待核清单。
