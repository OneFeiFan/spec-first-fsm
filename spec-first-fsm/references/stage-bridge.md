# 从生效条件走到开发交接

> 建单后，师傅一确认路线就要占住时段。琴房晚一点发门牌也不影响。现在要把这件事交给开发。

先保留[原问题](milestones.md)和两次补充。第一条补充说只确认路线也已占用，第二条说只回传门牌还没占用。给定每步至多完成一次、只看完成项且生效不可逆，五套候选就只剩一套。**假设重复请求要拒绝、占用和确认路线一起提交，谁来确认这两点？** 先把前提给有决定权的人看。这两条来自建模提议。

## 开发者实际会拿到什么

| 已经做完 | 这次请求 | 教学方案中的结果 |
|---|---|---|
| 已建单 | 师傅确认路线 | 确认并占用本单时段 |
| 建单、回传门牌 | 师傅确认路线 | 确认并占用本单时段 |
| 建单、师傅确认路线 | 再次确认路线 | 拒绝。时段和回执都不变 |
| 建单、师傅确认路线 | 师傅出发 | 还缺门牌，拒绝 |
| 建单、确认路线、回传门牌 | 师傅出发 | 接受。沿用先前占用的时段 |

完整的 `tasks.md` 按动作分工。每条请求的 `activation.at` 和 `activation.to` 能在 `tasks.json` 中查到生效之前和之后的依据。按 `observations` 找回 `derivation.source.model.evidence` 和原话。早于“只回传门牌”的阶段也未占用，晚于“只确认路线”的阶段也已占用。这一推断依赖不可逆性。拒绝重试和拒绝跳步另看顺序及办理前提。

## 复演教学例子

在技能目录执行。使用[补齐后的观察](../assets/induction/visit-answer.json)和[合成的责任表](../assets/induction/visit-owners.json)。先用 Python 标准库产生草案，后续沿用原有 Z3 环境。所有输出写到新位置。

~~~powershell
python -I -B -X utf8 scripts/milestones.py assets/induction/visit-answer.json --out visit-source
python -I -B -X utf8 scripts/stage_bridge.py visit-source --name 预约修琴 --version 教学第一版 --effect 占用本单的时段 --kind demo --out visit-brief.json
python -I -B -X utf8 scripts/discover.py visit-brief.json --out visit-review
~~~

打开 `visit-review/review.md`。检查原话、拟记效果、哪些顺序可换、第一次和重复到达时的行为。只在本教学例中模拟确认。以下命令只用于上述合成材料。

~~~powershell
$hash = (Get-FileHash -Algorithm SHA256 -LiteralPath visit-review/review.md).Hash.ToLowerInvariant()
python -I -B -X utf8 scripts/discover.py --prev visit-review --approve $hash --scope demo --quote "仅供教学验证上述合成场景，不用于项目采纳。" --out visit-demo
python -I -B -X utf8 scripts/build_contract.py visit-demo --kind demo --out visit-build
python -I -B -X utf8 scripts/handoff.py visit-build visit-demo assets/induction/visit-owners.json --out visit-tasks
~~~

这次演练有 6 个阶段、4 个动作。24 项请求中 6 项可以办理，2 项涉及首次占用。加入回执和计数后，126 个组合里有 7 个从初态可达，完整矩阵有 504 格。证明的目标是存在做完全部步骤的路径，且任何路径上本单最多占用一次。没有证明所有人都会办理、外部操作一定成功，也未证明别的工单不会抢到同一个时段。

## 真实项目的额外核对

1. 先用[原话审查](replies.md)和[生效条件](milestones.md)关联实际 `record` 和 `--review`。不能用演练稿改范围。保留原话、引文位置、撤回和未决。给定值仍须人工对照陈述的范围、条件和量词。
2. [转换程序](../scripts/stage_bridge.py)接受带摘要的推演目录。必须已收敛到一套规则，观察全部有明确依据，没有暂缓或未决，初态未生效且能走到生效。最多 32 个阶段、128 个阶段与事件的组合。若项目需要撤销、跨单或并发，换用[完整模型](model.md)。
3. 项目用 `--kind project` 创建待审草案，`--effect` 须逐字采用 `result.anchor`。检查原问题和实际效果是否同义。用[答复映射](discovery.md)把仍有效的声明逐项关联到可达行为和目标，给 `discover.py` 同时提供同一份 `--replies` 和核实后的 `--bindings`。若依据不够，保留缺口，不要把未经确认的提议写成原话。程序不会替人准备签收。
4. 仅在对方明确采纳对应范围后按[正常流程](implementation.md)编译、证明和交接。改变业务含义时，回到来源修订，另存新版本。用 `--revision-of` 保留前版和未决去向。核实各模块的事务、重试和真实交付证据。

若原话有“只推这一单”或“不考虑取消”，程序将仍有效的 `scope` 和 `outside` 引文分别放到草案的 `inside` 和 `outside`。原话映射的来源用 `material`，这两类的 `rows`、`goals` 留空。生效效果必须另有明确陈述。请对照固定的模型边界，用户要求跨单或支持取消时就不能沿用这份草案。中间有一次或多次原话修订时，按[跨版审查](replies.md)带入每一份记录。

## 为什么还要独立检查一次

转换时从空集出发走完所有合法后继，排除多余和缺失阶段，再把每条观察直接放到符合它的所有场景上。存在性用“至少一个”，全称用“全部”。整个过程无须重新搜索候选。

若有第二套不可逆规则，取新增生效阶段里最晚的一个，或删去的生效阶段里最早的一个。单独翻转它仍然不可逆。在这两套做法都满足的单一正向或反向观察下，该次翻转也会满足观察。所以只要逐个核实这些边界的单点变动都被某条观察排除，就能确认唯一性。混合正反条件、共享未知观察、顺序相关的例外不适用。与原文是否同义仍需业务复核。
