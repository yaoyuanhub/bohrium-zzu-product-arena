# tex-evidence-build v1.1.0

面向科研原件写作、勘误与 LaTeX 实编。入口见 [SKILL.md](SKILL.md)。把本目录放在平台的 Skill 资源根，或者把 `SKILL.md` 及同目录资源交给本地 Agent。Windows 可把下列命令的 `python3` 替换为 `python`。需要 Python 3.11 或更新版本。详细发现和降级策略见 [运行环境](references/runtime.md)。

## 最小实跑

从任意工作目录传入示例入口的绝对路径，并选择一个新目录。

```sh
python3 -B /path/to/tex-evidence-build/example/run.py /path/to/new-demo
```

示例材料是虚构的接口样本。签发单选 Trial station 的暖机记录，实测样本的参考、试验通道分别为 10.00、12.50 mV，差值 2.50 mV。两站参考通道恰有相同的读数。脚本实际生成 `out/paper/main.pdf` 和 `out/result.json`，在 `work/` 保存表格、来源、构建、书目、对象和页面的验证报告。示例候选结果见 [result.next.json](example/result.next.json)。

复核样例的来源和排版时，打开 `out/paper/main.pdf` 及 `work/pages/` 中真实渲染的页面。用 `work/final/build.json` 找到引擎、末轮日志和 PDF 指纹。给样例的主文换一个不存在的标签可以看到静态报告和实编收敛状态分开。对调两个表的标签可得到仍有编号的错绑，按原始题注修复后重编。

## 独立调用

```sh
python3 -B /path/to/tex-evidence-build/scripts/build.py inspect ./paper
python3 -B /path/to/tex-evidence-build/scripts/build.py audit ./paper --main main.tex --report ./work/audit.json
python3 -B /path/to/tex-evidence-build/scripts/build.py build ./paper --main main.tex --record ./work/final
```

各入口支持 `--help`。通用返回码 0 表示所调用范围通过，2 表示需复核或题面允许的部分状态，1 表示输入或执行失败。维护者可从真实日志和最终页追踪错误，再从同一原件复跑。正式案例及评测由平台提供。
