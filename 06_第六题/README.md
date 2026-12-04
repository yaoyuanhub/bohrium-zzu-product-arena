# academic-language-polish v1.3.0

面向期刊、学位论文、基金、审稿回复、摘要和会议稿的学术润色。给编辑 Agent [SKILL.md](SKILL.md)、实际正文、任务和可用证据。Agent 直接完成六步，先保存可编辑洁净稿，再交逐句表、术语、证据及不确定项。适用纯文本、Markdown、LaTeX 和实际任务所允许的原生格式。纯问答和纯翻译按用户所问处理。

```text
SKILL.md
README.md
requirements.txt
references/
  hedge-strength.md
  register-guide.md
  terminology-template.md
examples/
  polish-examples.md
src/
  reproduce.py
```

[证据强度](references/hedge-strength.md)管理命题级语义，[体裁](references/register-guide.md)管理文体和语气，[术语](references/terminology-template.md)管理作者定义、首现与复扫。

## 本地调用和交付

对能读写文件的 Agent 指定 `SKILL.md`、稿件、任务和输出目录。评测输入为 `/input/case.json`、`/input/task.md` 和实际原件，工作状态在 `/app/work`，真实成品和 `result.json` 在 `/app/output`。合同给数组、全文、枚举、嵌套对象或相对附件时逐字段映射。默认有 `case_id`、`register`、`language`、`status`、`status_reason`、`polished_text`、`edits`、`terminology`、`hedge_changes` 和 `uncertainties`。逐句条目记录原文、终稿、位置、类型和原因。严格对照时每条对应句保住自己的事实与证据落点。

[端到端教学例](examples/polish-examples.md)包含完整任务、证据、原稿、成稿和可解析结果。将输入部分给 Agent 按入口独立处理，再检查正文、逐句表和结果字段。物理稿件或事实材料缺失时保存可用部分，标明实际范围与缺口。无法读取关键输入时说明真实原因。原生 Office 文件和预览依当前安装工具。

## 包自检

默认编辑流程和资源自检无强制第三方包。自检使用 Python 3.8+ 标准库，从任意目录指定脚本绝对路径。准备分发时可同时复查 ZIP 的条目、大小和字节。`--out` 可以指定新的记录目录，省略时在 Skill 根生成 `results/`。

```sh
python -B /absolute/skill/src/reproduce.py --out /absolute/check/results
python -B /absolute/skill/src/reproduce.py --out /absolute/archive-check/results --archive /absolute/skill.zip
```

正常完成时可打开 `skill_manifest.json` 和 `run.log`。缺文件、无有效 YAML、不可读编码或归档不一致会返回非零并给实际错误。用退出状态和该次日志判断当前结果。
