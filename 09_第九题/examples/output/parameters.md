# 参数表 · 合成示意

| 参数 | 阶段与运行 | 配置 | 适用值 | 原件 |
| --- | --- | --- | --- | --- |
| 停留时间 | 采集阶段 R17 | 20 ms | 35 ms | run.txt L1-L3、observations.csv R2C3、registry.csv R2C1 |
| 初始配置字段 | stage-demo | default_hold_ms = 20 ms | 正式日志采用 dwell = 35 ms | controller.json J/default_hold_ms、run.txt L1–L3 |
| 配对定义 | 单个部件 | 同部件初末读数 | 末次减初次 | protocol.txt L4、pairs.csv |
| 外部报告 | stage-ref v2 | 复位后读数 | 描述性参照 | reference.txt L1 |
