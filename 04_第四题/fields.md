# 字段与判定约定

## 工作草稿

根对象包含 case_id（保留原值）、status、sources、claims、uncertainty、changes。状态 success 表示请求已全部处理，partial 表示仍有可用结论，undetermined 表示材料不足且无可确认结论，refused 表示受明确限制，failed 表示执行故障。状态在投影至平台契约时按该例枚举转换。除 success 外在 uncertainty 写明原因、受影响问题和接管位置。

|字段|写法与复核单位|
|---|---|
|sources[]|每个文件一条。file 是索引的相对路径；title、authors（数组）、year、version、identifier 按材料记录，未报告用 null。在元数据不明时记录具体原因。较大作者团队按材料实际署名。建议另记 source_location 定位书目信息、data_source 说明实验/队列/二手引用。文件字节 SHA-256 由脚本计算，指向所读版本。|
|subject / relation / object|一个实体在限定条件下与一个对象或数值的关系。relation 从 relations.json 选择，other 时 qualifiers.relation_text 保留原词；不给没有唯一标识的实体随意填外部 ID。|
|statement / qualifiers|可独立阅读的自然语言断言。qualifiers 用具名字段保存结局、组别、设计、单位、区间、显著性、方法、样本量及范围中适用的项。主语未知时停止强化断言。|
|interpretation|reported 为原文观察/报告；derived 为本次从给定值按已写明的算式推导；hypothesis 为有出处的解释或可能性；disputed 为当前材料内存在相反证据。无支撑的候选转入 uncertainty。|
|confidence / basis|high 原文直接且条件齐全；moderate 有可复核推断、估读或间接性；low 存在实质歧义。basis 明述证据强弱、使用的推理及其边界；这是对完整命题及其归属的判断。|
|evidence[]|每项 file、locator、role。support 支撑本条，context 补充测量定义/归属，counter 指向冲突来源。每条至少一个 support。disputed 同时给出 counter。|
|定位|普通文本 line:N 是块首行（1 起算）；PDF pdf-page:N 为物理页；JSON json:/a/0 为 JSON Pointer；CSV cell:R2C3 包含表头在内，从 1 起算。quote 取该块原文，可跨空白，解析后 exact 恢复原始块的实际空白，start/end 为块内 Unicode 字符零起半开区间，按相同提取器重建索引才能重放。在 PDF 另记印刷页、表图号等原文标记，必要时把对应图表作为独立证据。|
|视觉方式|mode=visual 无需 quote。file、locator 指向原 PDF 页/图；panel 给标签，region 是相对于整页/图、左上为原点的归一化 [left,top,right,bottom]，description 写实际看到的内容，inspection 写渲染/复读方法及读数精度。脚本只验图像定位形态。|
|uncertainty[] / changes[]|建议 {question,type,reason,location,next_check}；type 如 not_reported、unavailable、insufficient、conflict、runtime_error。明确材料范围。changes 保存纠正何项、依据和结果，仅记录实际改动。|

## 输出与复用

ledger 中 claim_id 锚定本例的主谓宾、条件、解释类型和来源版本；多个证据可共享 evidence_id。完全相同的记录可合并，语义近似由 Agent 复核，条件、单位、作者立场或版本不同分别保留。audit 提供候选、接纳、合并、拒绝计数与索引告警。

nanopubs.nq 使用 N-Quads。每条主张只有 head、assertion、provenance、pubinfo 四个命名图，主体、关系、宾语、模态和限定条件构成具名命题，避免把假说导出为无条件事实。provenance 保留每个证据角色、定位器与书目信息。pubinfo 包含本地标识与生成器版本；源论文作者列入来源。URN 用于本地复用，发布和签名需另行执行。[Nanopublication Guidelines](https://nanopub.net/docs/guidelines/)

