# 自编教学例

以下从 Skill 根执行。把 `tutorial-work` 和 `tutorial-out` 换成新建或未使用的路径。

```sh
python -B scripts/prepare.py examples/source.md tutorial-work/candidates.json --locator "Teaching note"
python -B scripts/revise.py examples/source.md examples/plan.json tutorial-out
python -B scripts/check_facts.py examples/facts.json tutorial-out/changes.json examples tutorial-out/fact-audit.json
```

候选计划展示定位，教学计划已填写作者决定。打开 `tutorial-out/polished.md`，查看将 `were heated` 修成 `was heated` 的句子，再对读 `review.md` 和三向读数报告。以下是教学案例对应的 `tutorial-out/result.json`，将其保存后运行下面的校验命令。

```json
{
  "case_id":"tutorial-ceramic-coupon",
  "status":"success",
  "artifacts":{
    "manuscript":"polished.md", "review":"review.md", "changes":"changes.json",
    "audit":"audit.json", "facts":"fact-audit.json"
  },
  "uncertainty":[]
}
```

```sh
python -B scripts/check_result.py examples/case.json tutorial-out/result.json --all-properties
```
