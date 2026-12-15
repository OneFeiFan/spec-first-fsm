# 共享名额与跨模块组合

## 同一个人可能收到几次通知

先把“谁”和“哪一轮”分开。甲放弃，乙也放弃，又轮到甲时，点第一张通知能否拿走第三轮资格？旧的放弃按钮会不会让新资格失效？先把用户要保留的结果写在先验记录里。期限到点时，先确认和先回收各走一次，检查最终归谁、能否恢复。没有证据时，计时、停机和并发顺序都属于假设。

[充电位示例](../assets/turns/config.json)固定甲、乙、甲三轮，另有一名现场申请人，只有一个名额。有效期为一至四个离散时段。允许一次中断和恢复，中断不暂停时钟。截止后只停止新增现场申请。hold_queue 为真时，轮间空档也为队列保留资源。计时、顺序或归属约定不同，应修订配置和对应先验。Config 的 text 填 spec_only.digest 对整份配置的摘要。

```powershell
python -I -B -X utf8 scripts/prior.py assets/turns/brief.json --out queue-prior
python -I -B -X utf8 scripts/turn_queue.py assets/turns/config.json queue-prior/prior.json --out queue-model
python -I -B -X utf8 scripts/prove.py queue-model/model.json --prior queue-prior/prior.json --out queue-study
```

这里有故意对立的假设，出现反例时查 analysis.json，不能签收。按[多种做法的对照](policy-review.md)限定每种做法独立的可达起点。forbid 只归入从该种做法真正可达的禁止边。能把名额发给下一人，只说明有机会。若有人可以一直不操作或被其他申请人抢先，就不能承诺一定轮到。

## 多组同类对象争用一份资源

用[打包台示例](../assets/networks/small.model.json)检查两个组同时派工的后果。组内任意两个同阶段对象可互换，调度只看每组数量。若输入会指定某个人、根据个体时间先后来处理、或不同身份能看到不同信息，就要在状态里区分这些人或改用[完整证明](proofs.md)。

```powershell
python -I -B -X utf8 scripts/count_network.py assets/networks/small.model.json small.json
python -I -B -X utf8 scripts/count_network.py assets/networks/cross.model.json conflict.json --previous small.json
python -I -B -X utf8 scripts/count_network.py assets/networks/no-signal.model.json hidden.json --previous small.json
```

第二条命令预期退出 1。两次派工后两个组可以同时占台。第三条去掉查看派工结果的动作。即便知道内部情况时能完成，调度员也未必知道应该先让哪一组交付。

### 怎样接入自己的模型

- groups 按组写总数 total 和可处阶段 places，每个名称全局唯一。starts 写完整的初始计数。人数守恒属于模型前提，资源上限若是要查的承诺，应单独放进 safety。
- actions 里每个动作有固定非负整数 duration 和一组 branches。每条 if 为真就产生一个可能结果，delta 同时加减多个字段。没有命中的动作不可选。用户只能选动作，不能选具体分支。拒绝可见或会改变状态时须显式建模。
- 用 $字段引用当前值，用 ?名称 引用 definitions 中已定义的布尔条件。循环定义、未定义引用、非守恒写入和越界都阻断求解。safety 对每个可达状态单独检查，违规状态仍展开，violations 留最短步数反例。unused 列出未走到的分支，需排查是否有误删条件。
- visible 仅列控制者实际能看到的字段。能记住自身操作，未被选择的动作不会在后台自行触发。goal 为目标条件。观察策略要求在所有仍可能的状态中都能执行所选动作，并能确认目标已达到。若有异步外部事件，须先写入动作的可能后果。
- bounds 中每项为最坏起点的耗时与同耗时下的步数。possible 允许挑选结果，strategy 只选动作并知道内部状态，observable 只用可见信息，inevitable 检查任何合法执行。stop 用步数检查所有动作能否停下，包括达到目标之后。null 表示相应保证不成立。具体哪一步可以循环看 nontermination。
- 相同组内各对象不可区分，动作只根据计数决定是否允许，加减后同计数的对象仍不可区分。在这些前提下同计数状态有完全相同的后继计数及观察。实际遍历的是计数可达图和可见历史对应的状态集合，未逐一列举所有带身份的排列。只对这里的计数规则负责。
- --previous 只复用同工具、同分组、同展开条件和同写入的已计算后继。匹配时还要校验整个旧结果与当前状态内容。reused_new 每项按沿用数、新算数排列。可达性、全部外部承诺、耗时和观察策略重新计算。来源不可信的快照不得复用。
- --work 和 --ms 控制搜索工作量和求解时间，文件读写与进程启动另计。退出 3 或 complete 为假都表示未决。退出 0 仅表示遍历完成且 safety 没有反例，还要核对目标、期限、停机和观察能力。该工具不给项目签发冻结记录。
