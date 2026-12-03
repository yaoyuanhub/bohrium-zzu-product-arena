# 按原案例契约交付

从 Skill 根目录调用，也可将脚本写为绝对路径。Case 和 result 均为 UTF-8 JSON。以下输出目录应指向本次案例自己的交付目录。

Linux 示例使用 `python3`。Windows 使用已安装的 Python 3 解释器，例如 `python -X utf8`。PowerShell 转存工具报告时请用 UTF-8；如控制台显示乱码，可先设置 `[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)` 和 `$env:PYTHONIOENCODING = 'utf-8'`。正式交付的 JSON 建议由程序按 UTF-8 写出。

```sh
python3 scripts/contract.py inspect /input/case.json
python3 scripts/contract.py check /input/case.json /app/output/result.json --output-root /app/output
```

先看原契约中声明的字段、类型及其他要求。核查外置产物时，按实际案例补充 `--artifact` 加结果里的 JSON Pointer；每个参数可指一个路径字符串或字符串列表。例如本例若规定 `deliverables.manuscript` 是稿件路径，则添加 `--artifact /deliverables/manuscript`。若为对象数组，直接指定实际文件字段（如 `/outputs/0/file`）。来源原件位于输入目录，内嵌稿件是文本，两者都不应作为输出文件路径送检。

读取报告中的 `errors` 与 `manual`，再对照 task.md 和原契约。遇到自由文字、脚本不识别的约束或不明的标识约定时，查看原文并核对；不要为了让工具通过而改契约或放宽必填项。若原件确实没有说明状态枚举或交付形式，保留输入标识、可编辑主结果、来源、变更和已知限制，并说明采用的表达。部分交付若同时存在，路径只能指向已成功写出的文件；按原契约在相应字段列明未交部分和原因。

机械错误返回非零。返回零时仍要读状态：`needs_review` 含待核的原文或约束，`mechanical_ok` 表示本次支持的机械检查通过。稿件是否可编辑、预览是否真实且版面完整、数值能否从实验原件推出、局部改写是否越界，需要用相应阅读器和来源进行核查。
