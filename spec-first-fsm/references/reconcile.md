# 分清哪些问题还需要问

## 从动作推出连带后果

针对“上游改了，下游还算不算”的需求，先给出事实、初态和动作，暂时不填连带撤销的选项。软件根据动作要求的事实与新建立的事实生成关系，分别尝试“办理时有效就够了”和“依据失效时跟着撤销”。原话没有交代的写入或先后顺序都是假设。查看[一个上墙授权示例](../assets/premises/photo.json)。

```powershell
python -I -B -X utf8 scripts/loss_rules.py assets/premises/photo.json --out photos
```

- 需要的事实写进 needs，不能同时为真的事实写在 unless，成功后建立和移除的事实分别填 adds 和 loses。用 quote 引出动作，say 用日常说法。需要的事实在动作里同时被消耗时，不默认有持续依赖。多种来源的同一事实若具有不同撤销责任，先拆开事实或按身份建模。
- 看 inferred.json 的 relations 和 scenarios。每一位 0 表示前提消失不影响既有结果，1 表示连带取消。每个场景有从同一起点出发的两条轨迹。只让所有保留的解释都能执行前缀，再比较一个后果。排序优先保护最坏情况下能排除的候选数。若后果本身不能直接看到，需继续寻找真实可见的差异。
- 原话支持的补充作为 observations，每项填 id、quote、status、trace、present、absent。前缀都成功，最后一步默认成功，明确拒绝用 allow 为假。给定结果为 given，附加假设为 assumed。deferred 每项填 before、after 和暂缓原话 quote。会揭开暂缓决定的问题放进 held。意见发生变化时保留旧稿和替代关系，按新版本重算。
- 加 --try-loss 可以假想材料没写的失效动作，仅在 extra 单列。它有助于找到遗漏事件，不能直接声明用户允许该操作。脚本只分析两种传播方式。保留历史但停止后续办理、需要补偿、部分撤销、异步执行或撤销本身可能失败时，另建候选。
- 如果没有可行做法，conflict 给出一组删去任何一条即可解除的矛盾。不能从这种矛盾推导用户规则。共同行动无法到达的分歧、无法观察的事实、在当前语言下效果一样的规则，都不能因找不到题目就视为已批准。

## 把几句话合起来再检查旧题

使用 [reconcile.py](../scripts/reconcile.py) 时，axes 把业务分歧描述为含义固定的真假命题。先从证据推导约束，不能为得到某个回答而写入结论。示例里的原文和解释都属于演练。

```powershell
python -I -B -X utf8 scripts/reconcile.py assets/premises/table-a.json --out before
python -I -B -X utf8 scripts/reconcile.py assets/premises/table-b.json --prev before --out after
```

- data 同[逐轮原话](replies.md)。rules 按意见引入的顺序写 id、basis 引文列表、status 和 test。given 只写用户明确说过的范围，interpretation 保留建模者的解释，defer 只冻结提问，withdraw 撤回原约束。用 replaces 列出被改口影响的旧编号。混合意见须拆成独立决定。
- 已确认和撤回都要逐条查看完整分句。问句、转述或含“应该”“吧”的猜测先保留为未决。暂缓不会让已确认的决定失效。替代范围必须涵盖原项的全部决定，局部变更要保留不受影响的部分。脚本检查字段是否覆盖，条件的含义仍要对照原话。
- questions 每项写 scene、ask、yes、no、test，以及 risk 重要性 1 至 3。每条 test 只表达一个决定。能用同一批原话裁决的问题合并，能被旧句和新句一起排除的举措不能再当候选。implied 是在给定解释和约束下推出的结论，basis 给出一组不能再删的依据。conditional 依赖额外解释，仍须确认。重开看 reopened。
- 退出 1 先看冲突和假设。退出 3 表明预算不足或范围太大，都不能签收。两种工具都由助手负责语义建模。对试算结果先追问“用户真说过这层意思吗”，再决定是否展示。

## 逐一反驳两个备选

有倍率、长度或时长时，将[原始量和换算后的量](scale.md)分别记入 `scale`。在两种做法都满足旧约定时，才拿具体后果给当事人比较。

有多项后果时，questions 可加 when 和 effects。when 写这个具体例子的触发条件，effects 是两个逻辑式组成的数组，依次写明“选一”和“选二”各自需要的**所有**结果，包括伴随的先后、代价和归属。test 表示主要决定。两个选项分别要能推出 test 和它的否定。查看[录播例子](../assets/premises/radio.json)。

若一边已被原话排除，另一边覆盖这个场景下所有剩余可能，implied_in_scene 给出场景内结论和依据。没有可行场景、选项放错边或还可能有其他做法时，先看 revise_scenario、inspection.results 的 conflicts 和 witness。不能倒推用户已经选择另一边。other_outcomes 提醒还有未列做法。条件场景中的见证只在该场景下成立。不能把一次选择扩展到其他条件。旧依据失效时重新检查。暂缓内容若能通过别的问题推出来，同样停问。
