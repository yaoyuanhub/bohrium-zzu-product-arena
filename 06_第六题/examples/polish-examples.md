# 五种短例和端到端教学例

本页为自编教学材料。修改理由与实际原改句对应。

| 教学例 | 原文 | 改文 | 类型 | 具体理由 |
| --- | --- | --- | --- | --- |
| 两处主谓一致 | The signal were stable, and the readings was reproducible. | The signal was stable, and the readings were reproducible. | grammar | 单数 signal 用 was，复数 readings 用 were。主语、形容词与两项判断原样保留。 |
| 限定正确 | Under dry conditions, the coating may expand. | Under dry conditions, the coating may expand. | no-change | 条件只针对干燥环境，may 准确表达可能性，原搭配清楚。 |
| 口语强化 | The model estimated a really small offset under steady loading. | The model estimated a small offset under steady loading. | register | 去掉口语加强词 really，保留 small、模型估计和稳态加载条件。 |
| 缩写首现 | The VK was estimated from the record. The VK remained stable. | The vibration kernel (VK) was estimated from the record. The VK remained stable. | terminology、no-change | 作者定义已给全称。改句一为实际首次展开。句二沿用规范缩写。 |
| 小数空格 | The reference voltage was 1. 25 V. | The reference voltage was 1.25 V. | format | 对照台账确认同一 1.25 V，仅格式，未改数值。 |

## 端到端教学运行

将下列输入段各存为所示文件，交给只使用 Skill 入口的 Agent。按工作状态记录 0–5，每步输出实际结果。

### case.json

```json
{"case_id": 1203}
```

### task.md

英文期刊 Results 润色。允许依教学底稿更正对机制证据的判断，保留观察句的范围与数值。用默认合同交付。词表采用下面作者定义。

### evidence.md

- T1：作者定义的规范写法为 “vibration kernel (VK)”，首现展开，之后使用 VK。
- N1：固定加载的切片试验记录 1.25 V，这里的 `1. 25 V` 是排版误空格。
- E1：记录的对比提示样品振动与接触位移关联。研究没有设立能识别因果的干预。

### manuscript.md

```markdown
## Results

The VK was measured. The reference voltage was 1. 25 V. The paired observations prove that vibration causes contact displacement. The mounts may also drift under steady loading.
```

### 示意洁净稿

```markdown
## Results

The vibration kernel (VK) was measured. The reference voltage was 1.25 V. The paired observations suggest an association between vibration and contact displacement. The mounts may also drift under steady loading.
```

### 示意 result.json

```json
{
  "case_id": 1203,
  "register": "journal",
  "language": "en",
  "status": "success",
  "status_reason": "",
  "polished_text": "## Results\n\nThe vibration kernel (VK) was measured. The reference voltage was 1.25 V. The paired observations suggest an association between vibration and contact displacement. The mounts may also drift under steady loading.\n",
  "edits": [
    {"location":"manuscript.md / Results / S01","original":"The VK was measured.","revised":"The vibration kernel (VK) was measured.","type":"terminology","reason":"根据 evidence.md / T1，在 Results 的实际首句展开作者定义的 VK。"},
    {"location":"manuscript.md / Results / S02","original":"The reference voltage was 1. 25 V.","revised":"The reference voltage was 1.25 V.","type":"format","reason":"对照 evidence.md / N1，删去小数点后的误空格。仅格式，未改数值。"},
    {"location":"manuscript.md / Results / S03","original":"The paired observations prove that vibration causes contact displacement.","revised":"The paired observations suggest an association between vibration and contact displacement.","type":"clarity","reason":"task.md 授权按 evidence.md / E1 更正证据口径。用 suggest an association 表达观测材料支持的关系。"},
    {"location":"manuscript.md / Results / S04","original":"The mounts may also drift under steady loading.","revised":"The mounts may also drift under steady loading.","type":"no-change","reason":"句法和搭配清楚，may 保留可能性，under steady loading 保留适用条件。"}
  ],
  "terminology": [
    {"term":"VK","final":"vibration kernel (VK)，后文 VK","first_at":"manuscript.md / Results / S01","unified":true,"note":"按 evidence.md / T1 展开并回读实际成稿。"}
  ],
  "hedge_changes": [
    {"location":"manuscript.md / Results / S03","from_level":5,"to_level":3,"note":"task.md 授权。evidence.md / E1 的观测设计只支持关联。"}
  ],
  "uncertainties": []
}
```

知识证据保持在 N1 与 E1 的适用对象内。若任务只授权语言编辑，S03 的科学判断应保留为作者原意，在未决清单指向 E1 请作者裁决。
