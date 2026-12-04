# 最终页与交接

~~~sh
python3 -B scripts/pdf_witness.py extract original.pdf --pages 2,7-8 --characters --render work/original-pages --report work/pdf-source.json
python3 -B scripts/pdf_witness.py out/paper/main.pdf --find 'Cycle count' --max-pages 4 --render work/final-pages --report work/pages.json
python3 -B scripts/check_result.py case.json out/result.next.json --path-field /source --path-field /pdf --project paper --final-pdf paper/main.pdf --build-record work/final/build.json --report work/result-check.json --publish-as result.json
~~~

打开成品渲染确认遮挡、裁切、字形、公式、图表物件、题注和索引。坐标使用未旋转页左上角 pt 及显示页变换。跨栏标题和高风险邻页按实际页面阅读。重复页眉页脚仍可查，接续表头只是后续核查提示。稀疏扫描页可指定 `--ocr --ocr-language eng`，保存真实页图和实际 OCR 记录并重读上下标、负号和希腊字母。局部片段在临时宿主内插入并重编，从实际页面核它引用的宿主与边界；按照合同确定是否交校样。

每个最终成品从交付树再读和复编，随后复制当轮 PDF，按合同记录可编辑源、结果实物、来源、不确定性和改动。可加 `--facts-report`、`--decision-report`、`--sources`、`--brief`，以便在原件、签发或草稿发生变化时阻止使用旧检查。将证据定位跑在最终草稿目录。需要成品列表时用 `--editions /products --entry-source /source --entry-pdf /pdf`，逐个提供 `--build-for PDF的合同路径 BUILD_JSON`。按 task.md 点清实际需要的所有稿件。

完成状态用案例自己的 `--status-field/--complete-status/--partial-status`。写 `result.next.json` 后验证，源、PDF、合同或事实冲突需修复。允许部分交付且确有可用产物时，记录准确状态、受限文件、缺件和恢复命令。验证以同目录临时文件原子替换结果。原候选和报告仍可独立检查。
