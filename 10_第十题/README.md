# 写作13｜LaTeX 写作与编译

**tex-evidence-build V5.0.1** 帮助科研写作 Agent 按原始材料和勘误修改 LaTeX 稿件，编译并交付可编辑工程。Skill 入口包含写作流程、工具调用条件以及部分完成时的交付要求。

- [Skill 入口](SKILL.md)
- [可运行的分组测量示例](example/USAGE.md)
- [科研写作的证据与修改记录](references/decision-writing.md)
- [依赖与运行说明](references/use.md)

需要 Python 3.8 或更高版本。编译时需具备稿件使用的 TeX 引擎、文献后端和模板依赖。在本目录运行以下命令可定位示例的主文件。

```sh
python3 scripts/build.py inspect example/project
```
