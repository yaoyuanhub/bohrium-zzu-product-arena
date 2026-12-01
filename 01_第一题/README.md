# 科研 PDF 文档解析 · v1.0.0

从原始科研 PDF 取得有出处的正文、段落、表格、公式与图片区域，由调用 Skill 的 Agent 按具体案例完成解析或问答。入口是同目录 SKILL.md。脚本可以离线运行，读取原件，在指定输出目录保存证据与结果。

## 安装与运行环境

将本目录整体安装为 Skill。Bohrium 加载后的目录为 `/skills/weekly-skill`。解析器是本作品的 Python 源码。开发实测 Python 3.11.7、PyMuPDF 1.27.1、jsonschema 4.19.2。完整模式使用 Python 3.10+，轻量后备路径使用 Python 3.9+。本地复现完整文字、表格、图像及公式处理可安装 `python -m pip install PyMuPDF==1.27.1 jsonschema==4.19.2`。这组固定版本供另建环境使用，平台执行先探测已有软件。在受限镜像中不需要联网安装。

| 能力 | 条件与已知边界 |
| --- | --- |
| 原生版面、渲染、线框表、文字对齐表 | 优先导入 pymupdf 或兼容 fitz。无精确线框时将行列与表头标为候选。纵排、复杂阅读方向、叠印文字和非规则表需要查原图 |
| OCR | 使用 PyMuPDF 所链接的 Tesseract 和已有语言数据，可用 `TESSDATA_PREFIX` 指向语言文件目录；`--language eng` 或 `chi_sim+eng`。扫描局部的坐标按实际像素映回原页。OCR 叠层的字体不能代表原公式。Windows 本地若原生库无法打开含中文的模型目录，可从该目录运行、用相对路径 `TESSDATA_PREFIX=.`，脚本和输入传绝对路径 |
| 无 PyMuPDF 的后备路径 | PATH 中可用 Poppler 的 `pdftotext -bbox-layout` 可提取带坐标的行；或使用已安装 pypdf 提取页级文字。后者没有行框、表格与 OCR。按 environment/resources.yaml 使用镜像提供的其他已验证工具补齐需求 |
| 输出校验 | jsonschema 可校验复杂 JSON Schema。未安装时内置校验器处理普通嵌套对象、数组、类型、枚举和必填字段。遇复杂约束会报告需补充的校验方式 |
| 预算 | 默认抽取 650 秒，外层看门进程另给 4 秒退出。每页落盘，重跑可复用缓存。案例 900 秒总预算还需留给 Agent 组装输出；可用 `--seconds N` 调整 |

依赖来源为 [PyMuPDF](https://github.com/pymupdf/PyMuPDF)、[Tesseract 语言模型](https://github.com/tesseract-ocr/tessdata_fast)、[Poppler](https://poppler.freedesktop.org/)、[pypdf](https://github.com/py-pdf/pypdf) 和 [jsonschema](https://github.com/python-jsonschema/jsonschema)。模型和第三方二进制不随 Skill 分发。

## 跑通最小示例

以下命令在 Skill 根目录执行。示例脚本在 demo/input 生成两页模拟校准记录及任务说明。第二页的续表含 Repeat 样本。最后两步演示调用者如何用实际单元格组装具体案例的回复。

```text
python examples/make_case.py demo/input
python scripts/run.py extract --case demo/input/case.json --work demo/work --out demo/out
python examples/review_demo.py demo/out demo/review.json
python scripts/run.py finish --case demo/input/case.json --out demo/out --review demo/review.json
```

示例结果为 `{"case_id":"synthetic-calibration","measurement":{"sample":"Repeat","value":3.75,"unit":"mV"}}`。数值、单位和样本分别指向值格、单位表头和行标签；可打开 demo/out/evidence/review-*.json 查看。该演示仅用于说明接口。

## 读懂工件

- `result.json` 是当前契约下的案例结果。抽取阶段先创建带 case_id 的待填草稿。嵌套必填值尚无证据时保留空缺。finish 读取 Agent 编写的 review，用当前 case 的真实字段替换草稿。
- `evidence/index.json` 记录任务、原始输出契约、输入相对路径、SHA-256、工作版本、可用 OCR 数据指纹、解析器、页数、每页状态和文件路径。缺失材料和失败文件单独记录。重复文件名使用相对路径生成不同的文档标识。
- `evidence/<doc>/pNNNN.json` 保留原生顺序与修整后顺序、原串、逐行来源、段落块、字号、字形基线、公式候选和公式编号来源。对于未嵌入的标准 Symbol 字体，单字形片段可依据原页实际绘制的字形编号恢复可核对的 display_text，原串与字形依据同时保存。嵌入字体或歧义映射需查看原页。native 坐标是去旋转后的 CropBox 空间，原点在左上、单位为 PDF 点；物理页从 1 计，印刷页标签独立存储。使用 render 子命令可在同一坐标系裁图。Poppler 按显示页的坐标，旋转页请用其对应渲染器复核。pypdf 只给物理页。
- `tables[].cells` 保留行、列（从 1 计）、跨度、框、文字和源行。column_headers 和 row_label 提供可复核的表头候选。图片、公式和文本块同样可以用 ID 引用。对齐法推断列的证据弱于规则线网格；尤其核对指数、各级表头、单位和横跨多列的值。矢量图可能没有图片对象，可用图号、题注和原页框定位。
- `evidence/<doc>/reading.md` 按页汇集可搜索的原行，标记跨页重复的边缘文字。页级 JSON 保留完整文本，方便核对。文档索引提供 PDF 自带元数据及书签、检测到的标题、跨页续表链接；标题级别、作者及单位、分段和跨页关系最终由 Agent 结合原页确认。
- `evidence/review-*.json` 记录最终状态、逐字段引用、不确定项和变更。源文出现冲突时在此记录双方证据。最后自行核对文件或图片已经生成且可打开。finish 校验结构与引用存在性；结论与原文语义是否一致需要阅读者检查。

## 形成其他案例的 review

review 中的 run_id 取自本次 index。result 含原 case_id 和输出契约字段，status 使用 success、partial、undetermined 或 refused，citations 是字段 JSON Pointer 到证据 ID 列表的对象，uncertainty 和 changes 为数组。指针规则中 `~1` 表示键名内的斜线。可为同一个答案字段引用数值、表头、单位和原页。示例程序仅用于模拟校准记录，正式案例由 Agent 根据实际任务逐项填写。

同一输入版本重跑可以复用工作目录。改变 PDF、案例、任务、选页、引擎或语言后使用新输出目录，避免混入上一版本。输出目录应放在案例输入目录之外。过期、缺失、加密及不可辨认的材料在相应字段写明原因。旋转、方向罕见或页边过密时优先复核原页。
