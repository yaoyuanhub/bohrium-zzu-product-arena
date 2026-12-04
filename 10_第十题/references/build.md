# 真实构建与首因诊断

~~~sh
python3 -B scripts/build.py inspect paper
python3 -B scripts/build.py audit paper --main main.tex --report work/audit.json
python3 -B scripts/build.py build paper --main main.tex --record work/rebuild --seconds 150 --passes 6
~~~

指定模板、主文件和工作目录优先。多入口查看 inspect 后给 `--main`，`--cwd` 可给工程内相对目录。静态 audit 只沿实际选定的入口和字面输入走可达树，报告找不到的输入、引用键、书目键和重复声明。动态命令或外部引用依赖真实构建证据。

默认直接运行 pdfLaTeX，主文件编译器 magic、`--engine` 和可达 Unicode 宏包能改变选择。编译时隔离源树，常规直编禁用 shell escape。显式出版配方可用 `--recipe latexmk` 或 `latexmk-ps`。检查案例提供的 rc 及相关命令和输入后，用 `--use-project-rc` 启用。缺 Perl 时在真实记录指出指定步骤；普通工程可显式使用 direct。原生 recipe 输出目录由实际 PDF 和日志验证。

历史 AUX、旧 PDF 和生成索引从工作副本清除。使用模板冻结的书目时给 `--bibliography supplied`，可用 `--preserve PATH` 指定真正属于来源的缓存型输入。当前 AUX/BCF 驱动 BibTeX/Biber，日志确认排版需求后才运行 MakeIndex 或术语后端。用模板指定的 MakeIndex 样式时给 `--index-style PATH`。特殊多索引以实际配方为准。等最后一次 TeX 真实读取后端产物，再检查稳定性与 PDF；早期引用警告保存在对应轮次。持续未解、重复标签、溢出版面或缺索引时，从末轮复核。

配方分设 PDF 与辅助目录时，按实际产物分别定位 PDF、最终日志、recorder 和 AUX。打开 build.json 的 final_artifacts 与 native_commands 查看实际位置和配方输出中的命令。项目里的同名旧 PDF 不作为新产物；若它是实际图件，用字面 includegraphics 声明或 --preserve 保留。原生配方输出含多个同名候选时，先确认实际作业再交付。

Biber 需要可读的 BCF 数据库与可写临时目录。主机出现临时文件权限或路径编码错误时，可在独立进程配置可写、简短的 TEMP/TMP/TMPDIR 和 PAR_GLOBAL_TMPDIR，并用同一输入复跑原生命令。Biber 的实际末轮读取和非空书目须能查到。Windows 上的 latexmk 和原生 MiKTeX 工具应使用兼容的 Perl；如果日志中 BibTeX 收到了 MSYS 的 /e/... 路径并无法读取数据库，先换原生 Windows Perl 后复核指定配方。

存在宏未定义、字体或模板缺件、对齐或组选项错误时，回到首个来源位置修一组相关错误。检查日志中的文件与行号和 recorder 实际输入。版式调整后重新核对公式中的正负、量纲和编号，宽表从列宽、分行、续页表头和脚注进行修复。

每次构建取 `build.json` 中的相对 `pdf` 路径。记录包括 source_files、实际命令、日志、诊断、依赖和 PDF 散列。review 时确认可读预览和实际缺口。可复编依赖实际发行版、字体、模板和资源；案例若要求字节一致，明确日期来源并第二次实编比较。可移植性取决于模板所用的运行环境。
