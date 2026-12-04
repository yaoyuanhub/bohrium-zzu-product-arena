# 证据回读、图表及 OCR

## 原文导航

- `anchor --id D1.B0012 --context 1` 返回全文块、原文节、近邻和可用坐标。 `--id E001` 默认读取最近一次成功写入的证据目录。要检查尚未发布的编辑，用 `--draft`。结构化表格块返回单元格 ID，如 `D1.B0012.R2.C3`，再次调用即可获得列头、组、原值和原生重读。 `--revision` 可交叉检查索引版本。旧 ID 或同名文件靠材料 ID、指纹和当前索引重新定位。
- `export-reading --section D1.S002 --out WORK/section.md` 保留所选节与子节的完整文本。可重复 `--section`，省略时导出全部。用 `--max-blocks` 限制每批，并把 `next` 原样传给 `--after`。锚点使用实际物理页和原生段落。
- `terms --limit 20` 返回原文里的全称与缩写候选。同一个缩写出现多种展开时，`conflicts` 保留不同语境。先看短引和块再决定同义关系。该候选不会自动修改知识点。

## 表和覆盖图

用 `visual --document D1 --page 8 --overlay` 得到原页 PNG 和带证据块 ID 的 SVG。 `--box X0 Y0 X1 Y1` 支持选区，坐标按显示页左上起算，以 PDF 点计。收据含旋转、页尺寸、截取范围和映射框。坐标不足时用原页核对。

候选会保存表格检测原值及真实坐标重读。 `native_match` 表示该值在目标位置可重读，科学条件还应核对题注、组、单位、分母与脚注。绑定时在 `evidence[].cells` 写精确 `row, column, value, group, sample_n, unit`，通过 `table_bindings` 独立写主张预期。跨页 `continuation.type` 区分续行、续列与待核。 `review` 或无可靠表头时按 [目视证据网格](evidence.md) 处理，原页命令和来源仍可回查。

## OCR 范围与环境

- 常规 `index` 使用 `--ocr auto`。原生文本和图像覆盖决定疑似扫描区域，任务关键词用于排序。 `--ocr off` 禁用， `--ocr pages --ocr-pages D1:2,3` 指定材料和物理页。
- `--ocr-language eng` 选语言。 `--ocr-max-pages 3 --ocr-page-seconds 15 --ocr-total-seconds 45` 限制实际调用。 `--ocr-data LOCAL_TESSDATA` 指向现有语言模型，必要时 `--ocr-engine pymupdf`。系统 Tesseract 可输出逐词置信度。PyMuPDF 内置引擎保留逐词坐标，未提供的置信度置空。无依赖、失败和超时留下状态及区域。
- OCR 单独标为 `source_layer: ocr`，引用前回看字符、数值、符号和位置。索引签名、原件及配置相同可复用。使用 `--refresh-index` 重新跑。同一案例的旧版 PDF 底稿重建索引后按原文与页重新绑定，已完成结果保留原回执。
