# 原件、决定与逐段校对

有冲突时分别裁定来源证明了什么、签发允许改什么。先核签发日期、版本和授权组，再读日志、表格、方法和脚注。未签发建议可以作为冲突线索。同一结论的每处正文落点都须复验。对局部编辑，保留宿主的适用条件、插入语法、既有引用键和结论强度。

~~~sh
python3 -B scripts/manuscript.py extract input.pdf --pages 2,4-5 --report work/source.json
python3 -B scripts/manuscript.py discover data --task task.md --draft out/paper --query "warm run" --report work/hits.json
python3 -B scripts/manuscript.py verify decisions.json data out/paper --report work/decisions.json
python3 -B scripts/manuscript.py audit-edits work/source.json edits.json --sources data --draft out/paper --report work/edits.json
~~~

`discover` 默认每问最多 3 个候选、总共最多 12 问。任务文件默认只供生成查询；明确来自用户任务的观测可用 `--include-brief` 纳入检索。候选分散到实际文件/页，并附前后文。打开原文件判断候选是否真的支持、限定或反驳对应论断。

决定数组每条写 `id/issue/decision/state/evidence/targets/stale`。状态为 `resolved/bounded/open`，后两者给 `limit`，正文体现已知限制。来源和目标给相对 `file`、唯一 `quote`、可选一基 `page`、`source_sha256`、`segment_id`。证据的 `role` 用 `supports/qualifies/contradicts`。可加 `parser_version` 与 `extraction` 记录选项。源文件变化、短引消失、位置重复或旧说法残留时重新裁决。OCR 源证应同时保存实际页图、语种和 TSV 检查结果，词语读不清时明确限制。

逐段审计从 extract 的段 ID 出发。映射记录用 `source_ids/targets/change_type/reason`，目标是修改后实际原句。拆并标明 split、merge 或 restructure。实质改变提供 `authority:{file,quote}`，单位转换再给 `conversion`。机械审查定位漏段、重复、数值和保护项差异。两种语言里的同义关系、否定作用域、变换后科学含义仍须逐段对读。

DOCX 提取保留一基主体段、表、行、物理列和合并状态。涉及页眉、文本框、修订或复杂公式时另查原生文档和真实渲染。需要结构化交付时保留实际实体 ID、出处和限定；关系图须核端点、方向及每条边的证据。
