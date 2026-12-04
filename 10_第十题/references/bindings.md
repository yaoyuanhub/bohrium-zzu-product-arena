# 对象、编号与书目归属

确认引用句本来要带读者到哪里。把表/图题注、章节标题、公式指纹或参考条目元数据写进断言。用实际 recorder 范围和主/章 AUX 核接入，真正打开打印页和跳转。表图将 label 放在对应 caption 后。外部稿使用的键需要留清楚改名映射。

~~~json
[
  {"key":"tab:test","kind":"table","identity_contains":"Warm-run voltage",
   "call_file":"main.tex","call_contains":"records warm-run voltages"},
  {"type":"citation","key":"demo-note",
   "metadata":{"title":"Fictional Voltage Reading Protocol","year":"2026"},
   "call_file":"sections/methods.tex","call_contains":"protocol note"}
]
~~~

~~~sh
python3 -B scripts/build.py build paper --main main.tex --record work/after --bindings bindings.json --baseline work/before/build.json
~~~

对象支持 table、figure、section、equation。公式去空白和常见对齐控制符后仍核运算方向、上下标和运算顺序。需要检查整条表达式时用 identity_equals，片段身份检查用 identity_contains。复杂 align 的多个子编号、动态标签或跨文件展开需看最终页和源文件。baseline 记录宿主移动、内容变化、调用改向、编号/页变化或缺失。合法变化回到原件写明；已编号仍有可能绑错宿主。

书目检查按正文调用、后端日志声明的实际数据库、载入的 .bbl、title/year/doi 等区分同名条目。打开最终参考文献页核实际印刷的实体，再读被引用的原始论文，判定它支持方法、哪一条结果或哪类条件。
