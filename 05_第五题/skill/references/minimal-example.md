# 干净目录教学练习

把 [屏蔽台原文](../assets/synthetic-primary-material.json)、[开放台原文](../assets/synthetic-secondary-material.json) 分别复制为 input/primary-material.json 和 input/secondary-material.json，将 [教学候选](../assets/synthetic-candidate.json) 保存为 work/candidate.json。全部材料为虚构。本页命令里的 TOOL 指向解压包的 scripts/graph_tool.py。

```sh
python3 "$TOOL" index --input-dir input --output work/index.json
python3 "$TOOL" build --candidate work/candidate.json --index work/index.json --output-dir out
```

预期两篇各一段，得到五个节点和四条边。方法查到 phase-tap，Cell Z 查到两个歧义候选。直接路径命中 screened-report。开放台查询命中 open-report。温度查询无匹配。

另把下面合同写入 input/case.json。阅读 out/query-results.json，用实际查询和原句在 out/result.json 写 case_id、status、queries、uncertainty 和 changes。至少在 queries 中保留每条实跑查询的 ID。正式交付还须附直接答复或证据缺口。

```json
{"case_id":"fictional-phase-tap","output_contract":{"case_id":"string","status":"string","queries":"array","uncertainty":"array","changes":"array"}}
```

```sh
python3 "$TOOL" check-result --case input/case.json --result out/result.json --graph out/graph.json --queries out/query-results.json --validation out/validation.json --output out/final-validation.json
```

增量、严格终检、固定附件和最终输出根见 [入口](../SKILL.md)。
