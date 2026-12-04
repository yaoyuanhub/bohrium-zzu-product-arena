"""Render an author-facing audit from the actual editable artifact ledger."""
def render(ledger,result,plan):
    issues=result["uncertainty"]
    docs=[f"# 引用核对记录 · {ledger['case_id']}",f"本次输出涉及 {len(ledger.get('records',{}))} 条原始著录，"
          f"{len(result.get('citation_map',[]))} 处有来源的引文，{len(issues)} 项待核。"]
    if ledger["kind"]=="catalog":
        docs.append("## 文献条目来源")
        for k,r in ledger["records"].items():
            loc=r["origin"]
            docs.append(f"- {k} → {r['canonical']} · {loc['file']}，记录 {loc['record']}")
    if plan.get("identity_checks"):
        docs.append("## 输入文献的出版物身份核查")
        for check in plan["identity_checks"]:
            docs.append(f"- {check['record']} · {check['status']} · "+(", ".join(check['original_documents']) or check.get("DOI","")))
    section=None
    for idx,c in enumerate(result.get("citation_map",[]),1):
        if c["scope"]!=section:
            section=c["scope"]
            docs.append("## 引文 · "+section)
        docs.append(f"### {idx}. {c['location']}\n\n{c['anchor']['exact']}")
        change=next((ch for ch in ledger["changes"] if ch.get("final_anchor")==c["anchor"]),{})
        if change.get("before") and change["before"]!=c["anchor"]["exact"]:
            docs.append("原稿："+change["before"]+"\n\n修改依据："+str(change.get("reason","")))
        for link in c["links"]:
            row=ledger["records"][link["canonical"]].get("item",{})
            docs.append(f"- {row.get('title') or link['canonical']} · {link['canonical']} · {link['basis']}。{link['why']}")
            for p in link["proofs"]:
                source=p.get("original") or p["file"]
                quote=" ".join(p["quote"].split())
                if len(quote)>350:
                    quote=quote[:347]+"…"
                docs.append(f"  - {source}，{p['locator']}。原文摘录：{quote}")
                if p.get("table"):
                    t=p["table"]
                    docs.append(f"  - 表内位置为 {t['row']} 行、{t['column']} 列，读数 {t['value']}{t.get('unit','')}。")
                if p.get("selected_field"):
                    f=p["selected_field"]
                    docs.append(f"  - {f['field']} = {f['value']} · {f['locator']} · "+", ".join(f"{k}={v}" for k,v in f["where"].items()))
                if p.get("page_image"):
                    filename=ledger.get("source_snapshots",{}).get(p["page_image"])
                    if filename:
                        docs.append(f"  - [核对原页裁图]({filename})")
            if link.get("calculation"):
                rule=link["calculation"]
                docs.append(f"  - {rule['kind']}，操作数 "+"、".join(str(v["value"]) for v in rule["operands"])+f"，带符号结果 {rule['result']}。")
    if ledger.get("decisions"):
        docs.append("## 身份与字段决定")
        for d in ledger["decisions"]:
            if d["action"]=="correct":
                docs.append(f"- {d['key']} · {d['field']} · {d.get('before')} → {d.get('after')}")
            else:
                docs.append(f"- {d.get('keep')} / {d.get('other')} · {d.get('reason')}")
    if ledger.get("field_decisions"):
        docs.append("## 书目字段核对")
        docs.append("完整原值、作者次序、文件指纹及字段决定见 [field-evidence.json](field-evidence.json)。")
        for d in ledger["field_decisions"]:
            if d["field"] not in ("volume","issue","number","page","DOI") and d["action"] not in ("inherited","verified","corrected"):
                continue
            witnesses="；".join(str(w.get("original") or w["file"])+" · "+w["locator"] for w in d["witnesses"])
            docs.append(f"- {d['record_id']} · {d['field']} · {d['after']} · {d['action']} · {witnesses}")
    if plan.get("coverage"):
        docs.append("## 原稿处理索引")
        for c in plan["coverage"]:
            docs.append(f"- {c['unit']} · {c['location']} · {c['action']} · {c['reason']}")
    if issues:
        docs.append("## 待核")
        for i in issues:
            docs.append("- "+" · ".join(str(x) for x in (i.get("location") or i.get("key"),i.get("claim"),i.get("type"),i.get("reason"),i.get("next_step")) if x))
    return "\n\n".join(docs)+"\n"

