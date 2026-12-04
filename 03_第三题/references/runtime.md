# 运行、契约与恢复

核心命令需要 Python 3.8 或更新版本。正文格式支持 Markdown、纯文本、LaTeX、JATS、DOCX、HTML 和有明确节树的出版者 JSON。JATS 会拒绝自定义实体声明。PDF 使用已安装的 PyMuPDF，缺失或读失败时尝试 Poppler 的 `pdftotext` 和 `pdfinfo`。可用 `visual` 渲染单页，默认 PyMuPDF，其后备为 `pdftoppm`。可按需请求 Tesseract 及实际语言包。所有工具从本地环境调用，保留用过的后端。无文本层、扫描和复杂图表需回到目标原页。

用 `visual --box X0 Y0 X1 Y1` 指定显示页上的目标区，单位为 PDF 点、原点为左上。执行前先从块坐标确认区域。命令同时记录原生文本量和可取得的图像覆盖。请求 OCR 时按单目标页执行，默认 45 秒且上限 90 秒。OCR 缺失或超时保留图片和渲染收据，可转人工目视。带 OCR 的混合页应避免仅凭全页页眉判定正文可读。

案例根目录内的原件可在 `materials`、`input_files` 等字段给出名称或路径映射。使用 `--material` 补齐特殊清单；绝对路径须位于案例根目录。 `outline` 返回实际块范围和章节来源，`reading.txt` 保存完整可读视图。索引保留被过滤的 PDF 页眉页脚以及空白页位置。Markdown 行、DOCX 元素和 JATS 段使用各自基准。PDF 书签、标题字样、表格和版面为提取线索，复杂合并表和没有明确结构的文档需回看原件。

## 投影到实际契约

支持字段名列表、字段类型表及 JSON Schema。常见嵌套类型、必填、数组、枚举和禁止额外属性可用标准库检查。有部署好的 `jsonschema` 时使用其实际方言校验更多关键字；无支持的关键字会给出错误和草稿。外部引用需要先兑现为案例内可验证的契约。

常见别名还包括 `article_card`、`section_summaries`、`key_concepts`、`source_refs`、`bibliography`、`reader_answers`、`study_limitations`、`run_status`、`uncertainties` 和 `revision_log`。映射经原结构校验，特定用途的 `summary` 等自由字段用显式映射。 `projection-audit.json` 逐层记录实质值、允许空值、未完成和未配置。 `runtime.json` 记录 CLI 用时与首次合法、首次有证据和完成时点。

标准字段自动映射到形状相容的 `card`、`sections`、`concepts`、`evidence`。未读取时可用 `checkpoint-fields.json` 明确初始值。进展输出用 `fields.json` 做案例专属映射，支持 `{"$claim":"C1","pick":"text"}`。生成器自动选择常见合法阶段状态，专属枚举用实际映射。严格任务的 JSON 只允许契约内字段。附件由 `output_files` 或 `deliverables` 声明。将定稿放在工作区 `attachments/文件名`，或用 `attachments.json` 映射。 `knowledge.tsv` 默认在工作区，案例明确声明同名文件时自动进入正式目录。若任务要可编辑工件及 PDF/PNG 预览，先用环境已有工具实际生成、打开核验，再暂存。默认主 JSON 为 `result.json`，无指定附件列表时也生成 `notes.md`。

## 恢复

保留原 `--case`、`--work`、`--out`。 `check` 从输出文件复验契约、哈希和当前投影。发现不合法的草稿看 `partial.json`；原件改变则执行 `index`，更新所涉主张、签名和人工回读。写入间中断后以同一底稿、映射、附件和完成开关重试原命令。事务记录标出提交前后哈希和完成状态，可识别旧稿、半写入和人工修改。保留已发表的有效主张 ID；移除错误主张或改写已完成版时使用新的输出目录。阅读长文时可先提交阶段结果，再读剩余章节；在可用时间约剩五分之一时优先保住结果和复核说明。

从 v3.1 迁移时保留其输出与工作区，以新工作、输出目录运行 `init` 和 `index`。对照新问题清单、章节顺序、原件哈希与物理页重新绑定旧短引。使用新索引签名和实际任务回读生成新回执。已生成旧版结果仍可用其原版本命令验证。
