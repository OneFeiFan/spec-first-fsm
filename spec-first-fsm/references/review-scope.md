# 推演前先查这件事是否已回答

一次只选一个会改变业务结果的问题。有[多轮原话审查](replies.md)时，沿用该决定的 `topic`，即使措辞变了也不要换编号。把当前 `review.json` 传给 `route_probe.py`，同时在输入里加 `record`。

```powershell
python -I -B -X utf8 scripts/route_probe.py routes.json --review current/review.json --out checked
```

例如首句是“有领取单。”，追问“交给谁？”后用户答“交给本人。”。假设两条声明编号分别是 A 和 B，后者的主题为 `recipient`。输入中的相关字段如下，`seal` 须复制当前审查记录的实际值。

```json
{
  "source": "有领取单。\n交给本人。",
  "record": {
    "seal": "当前审查记录的摘要",
    "topic": "recipient",
    "anchors": {"领取单": "A", "本人": "B"}
  }
}
```

`source` 按顺序用一个换行连接 `opening` 和每次 `reply`，保留段内原文，不插入问题。把任务、关系和额外条件里的全部 `anchor` 逐一对应到仍有效的声明。相同摘录共用一个编号，需要区分时补全引文。每个摘录必须是该声明主引文或某条 `also` 的连续片段，不能跨轮拼接、引用失效声明或只在提问中出现的词。

查看 `routes.json` 的 `review`。上例若 B 是明确陈述，状态为 `decided`，即使只引用 A 也不会重问。

- 同主题已有决定、范围、排除或明确暂缓时，分别返回 `decided`、`scope`、`outside`、`deferred`。暂缓保留未决。遇到冲突或需要核对的标注和依据时返回 `conflict` 或 `review`。这些情况均停止推演。
- 新主题 `new` 和未决主题 `pending` 允许比较假设。撤回一项决定不代表选择相反结果。没有审查记录时同时省略 `record` 和 `--review`，此时 `unbound` 只检查摘录逐字存在于输入原话中。

`probe=true` 仅表示可试算。所有结果都未采纳、未冻结。程序重建并核对给定的审查版本，无法确认它是最新版或验证完整旧版链。防重问按主题编号精确匹配。发问前还要检查同义问题、未被引用的原话以及短摘录省略的否定、条件和例外。引文能定位原句，无法证明助手补出的关系、数量或规则成立。
