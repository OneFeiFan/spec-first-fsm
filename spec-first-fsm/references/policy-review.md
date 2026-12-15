# 比较多项政策合用的后果

适用于多项规则共同决定同一资源或承诺，例如补位次序和截止处理。先问哪一项是原始要求、哪一项只是待比较的主张。已确认的条件用来筛选，未确认的只做条件试算。没有授权时不修改项目，也不把演练答案写成产品决定。

## 从一个共同场景出发

1. 查清已有研究各自默认了什么。若一份假定截止后继续办理，另一份正在争论能否办理，单独的结论不能直接相乘。用同一份有限模型明确动作何时放行，哪个条件优先，哪个字段在一场中始终不变。若合并方式有多种解释，保留为新分歧。先记独立预期再按[完整矩阵](proofs.md)求解。
2. 每种组合有唯一初态，且筛选初态的字段在全过程不变。按[有限观察](uncertainty.md)准备 mapping.json。政策键与 class 相同，引用同一份第六版完整矩阵，不使用 before。操作和观察依据来自业务方。比如禁止扫码只能说明未入座，不能由此断言已经给另一人留位。
3. 用 claims.json 把原始目标归为通俗的承诺。mapping_sha256 取 mapping.json 的文件摘要。claims 的键为承诺编号，每项包含 text 和 goals 数组。例如 `{"text":"叫号后仍有一条确认路径","goals":["G2"]}`。每个目标恰好用一次。只允许把同一承诺下、仅起点筛选不同的窗口放在同一组。核对每个目标的来源与量词，不能靠改写名称改变原意。

```powershell
python -I -B -X utf8 scripts/policy_review.py mapping.json claims.json --suppose Capacity Called --out review
```

--suppose 列本轮假定同时需要的承诺编号，不写则全部对照。输出 review.json 和 report.md。只读取现有证明，不修改锁或重新求解。核对原矩阵的 blockers、待确认假设及反例。综合比较可能故意同时列出相反主张，不能用这份矩阵直接交付开发。

- avoid 看本政策是否能到达禁止状态。reach 看是否存在一条路径。recover 针对每个实际发生的前提，问是否仍有一条路，不承诺一定完成。window 比较声明的交错。反例中出现拒绝要明确标出。
- 一个未触发的恢复前提不能算通过。缺少适用窗口、混合起点、未能归属的反例或暂未支持的义务一律保留未决。unknown 返回 3，停止推荐。证据结构出错返回 2。
- conflict 返回 1，展示一组删去任一条件后就不能排除所有候选的冲突。这组条件未必是数量最少的冲突。此结论限于已列候选，允许另提做法。
- single 只剩一种条件相符的候选。说明还会放弃哪些承诺，不代用户采纳。compare 至少有两种可以继续比较的候选，生成 study.json。此时再使用 belief.py 和 check_belief.py。如果多轮举例确有依据，先用 rehearse.py 增加同一政策下的假想新场景。不要对真实比赛做重置。

## 让业务方看到实际后果

反例常停在问题已经无法挽回的那一步。若人还没察觉，继续推到当事人真正提交请求、拿到回执的时刻。用同一串动作对照另一种政策，读者不必去找矩阵中的状态编号。

```powershell
python -I -B -X utf8 scripts/policy_trace.py mapping.json review/review.json --policy "确认留位、保留已叫号" --claim Called --then close confirm --compare "叫号留位、保留已叫号" --out explain
```

--policy 和 --compare 取政策编号，--claim 取承诺编号，--then 之后是映射中可尝试的操作。脚本核对存档版本、反例前后衔接和回执。若同一承诺有多个反例，用 --goal 选定。没有可重放路径时不要凑出故事。出现不确定回复时表格会列出该步的可能回执，逐行汇总不表示可以任意挑选组合。

## 逐题记录

对 recover 目标，报告还会指出从哪一步起当前所有相容状态都失去了补救路径。结合 --target-text 写经核对的目标说明，原始谓词和状态编号在 trace.json 中。把“以后没有路径”和“这次被拒绝”分开。承诺的适用前提可能在更晚才出现，不能说空位在截止时就已产生。

```powershell
python -I -B -X utf8 scripts/belief.py review/study.json --out plan
python -I -B -X utf8 scripts/check_belief.py plan
python -I -B -X utf8 scripts/policy_dialogue.py plan --decision --watch Called --out q1
python -I -B -X utf8 scripts/policy_dialogue.py plan --prev q1 --choose 2 --quote "当事人的确切回答" --out q2
```

仅对 guaranteed 策略出题。只展示 next.md 的当前问题。真实场景里只询问看见的结果，用 --observe 序号记录。业务方确实可以决定时，首轮加 --decision，后续从记录中继承。本轮是事实核对还是政策问题，以 session.json 的 status 为准。--watch 仅在不同选项会改变该承诺的结论时显示影响。每次答复都要保留原话，措辞含糊就先澄清，不把“应该是”当成正式批准。

- 暂缓用 --defer，回答时从暂缓目录继续。撤销用 --undo，回到原分歧后再改答。候选外的做法用 --other，保留原话并暂停套用旧选项。
- 变更模型、证据或工具版本后，用新计划和 --revision 旧目录 --quote 修订理由另开记录。只保留历史关系及自由意见，不继承旧答案。open_notes 列出仍须办理的旧意见。即使只剩一个候选也要列为待审，转入[需求审阅](discovery.md)时逐项注明原句、处理方式和新证据。识别结果永不等于授权。
- --path 只用于纸面试演。候选间能分得清仍可能都不符合原要求。审核人应对选定的范围另做完整证明。只有明确采纳对应审阅页且义务通过时才可[交接开发](implementation.md)。
