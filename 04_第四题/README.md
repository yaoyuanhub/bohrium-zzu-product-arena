# Nanopublication Evidence · 1.0

把论文中的一项观察、推导或解释连到最小证据和来源版本。Agent 完成研究语义判断，本地工具负责匹配、去重、引用复放和 RDF 序列化。[运行入口](SKILL.md) · [字段字典](fields.md) · [关系词表](relations.json)

## 运行真实论文示例

在本目录下用 Python 3.9+ 运行下列命令。示例从 LIGO/Virgo 合作组论文的摘要第二句分别提取频率变化和峰值应变。输入为短摘录，其版本指纹对应摘录文件，原论文标识和原句位置在草稿的 sources 字段。示意结果为 2 条断言，逐条给出证据位置、单位和依据。[原文及署名](https://arxiv.org/abs/1602.03837v1)

```sh
python -B examples/gw/run.py work/gw
python -B scripts/nanopub.py check examples/gw/case.json work/gw/result.json
python -B scripts/replay.py work/gw/ledger.json --root examples/gw
```

可打开 work/gw/result.json、nanopubs.nq 和 replay.json。示例问题是“频率如何变化，峰值应变是多少”；预期返回 35 → 250 Hz 和无量纲的 1.0 × 10⁻²¹，独立复放 2 处证据。正式案例按各自契约输出。

## 教学题集

[20 道练习](examples/practice/exercises.md) 使用四份明确标注的合成稿，依次考察实验测量、算法消融、观测关联和等效检验。先给练习者材料及题目，逐项检查拆分、限定范围和最小证据，再与 [20 条带证据的参考标注](examples/practice/gold.json) 对照。重放参考标注的完整命令如下。

```sh
python -B scripts/nanopub.py index --root examples/practice --out work/practice-index.json examples/practice/detector.md examples/practice/retrieval.md examples/practice/field.md examples/practice/optics.md
python -B scripts/nanopub.py build work/practice-index.json examples/practice/gold.json --out work/practice
python -B scripts/replay.py work/practice/ledger.json --root examples/practice
```

## 接入与维护

评测安装文件夹为 /skills/weekly-skill，入口 SKILL.md 放在根目录，运行时写入 /app/work 和 /app/output。基础命令只用 Python 标准库。PDF 需要系统的 pdftotext（Poppler）；如不可用，已有的 pypdf 可作为后备。正式 JSON Schema 全量检查使用可选的 jsonschema。视觉判断使用环境已有的 PDF 渲染、图像查看与 OCR。普通文本、表格和给出的两个示例离线即可重放。在 Windows 终端可设 PYTHONUTF8=1，保留 Unicode 输出。

文本定位依赖相同文件字节与文本提取方式。页内乱码、双栏错序、低清图像应回原页记录视觉证据。没有可读材料时保留问题、状态及人工接管位置。仅从文字匹配无法判断因果、归属和证据充分性，需要按 SKILL.md 的复核步骤处理。字段映射需要阅读当例契约。N-Quads 可用支持 RDF 1.1 的解析器读取四图；导出物使用本地 URN。工具不会连接发布服务。

扩展关系时同步更新 relations.json 和教学对照标注。更改定位器或规范化方式时提升索引版本，重建索引并复跑上述两个示例。将新问题的最小复现、原材料版本、错误定位和期望语义一起保存，即可比较规则更改的影响。

