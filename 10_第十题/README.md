# 写作13｜LaTeX 写作与编译

第 10 题的参赛作品为 **tex-evidence-build 4.0.0**。输入科研材料、目标模板和编辑要求，交回可继续编辑的 LaTeX 工程、实际构建的 PDF、来源定位和修改记录。

- [Skill 入口](SKILL.md)给出从审题、写作到构建和交付的步骤。
- [最小示例](example/USAGE.md)包含可编辑工程、原始读数、调用命令和示意输出。
- [使用与维护](references/use.md)介绍依赖、适用范围和公开方法来源。

Python 3.8+，编译需案例指定的 TeX 引擎、文献后端和模板依赖。从本目录运行以下命令可检查示例入口，并用一个新的记录目录构建。

```sh
python3 scripts/build.py inspect example/project
python3 scripts/build.py build example/project --main main.tex --bindings example/bindings.json --record build-q10-demo
```

检查报告列出源文件、命令、诊断、成品路径和对象匹配结果。遇到动态宏、复杂表格和文献支撑范围时，按 Skill 指引与原件、成品对读。
