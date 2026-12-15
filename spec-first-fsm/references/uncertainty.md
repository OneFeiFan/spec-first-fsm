# 信息不全时怎样提出有用的问题

先固定观察者。例如换班人员只能看到重启后留下的记录。原当事人的记忆、后台真值、旧手机上的日志都不能暗中成为他的操作依据。另写知道得更多的人或取得新凭据的分支。

## 比较有限个解释

```powershell
python -I -B -X utf8 scripts/belief.py assets/uncertainty/fork.json --out case-a
python -I -B -X utf8 scripts/check_belief.py case-a
python -I -B -X utf8 scripts/ask_policy.py case-a --out branch-1
```

对照[封面提示可见](../assets/uncertainty/fork.json)、[封面提示不可见](../assets/uncertainty/secret.json)和[存档与收据都丢失](../assets/uncertainty/no_record.json)。先写共同场景，再写每个可能世界的真实前史 history、待识别的归类 class、可能起点 start 和完整后继表 table。后继表按当前状态、操作、可见回复嵌套，值为所有可能后继的列表。每个状态必须对每个操作有回复。被拒绝也写出来。若看不出成功与否，使用同一回复。额外取证在 evidence 中单列动作编号及其适用前提。

每一步只按所选动作和实际可见回复收窄候选集合。先广度搜索找最短情境，再从只剩一种解释的集合反推。某个动作的所有回复都能继续判定，才能得到最坏情况下的步数。最少补证按额外动作种类计数，假定允许按表重复使用。对照另一个独立的小域枚举工具，查看是否枚举全体非空子集或只枚举可达集合。

| 结果 | 能告诉用户的事 |
|---|---|
| guaranteed | 对手选任一允许回复也能判定。沿 current.policy 的 action 和 after 分支继续，worst 是最坏步数 |
| possible | 至少有一段可判定历史。另一些回复可能一直让人无法区分 |
| partial | 可以排除部分解释，仍不能唯一确定 |
| indistinguishable | 任何有限可观察历史都无法排除现有类别 |
| unknown | 预算未够。不能据此断言等价或可恢复 |

current.split 是最早排除一种解释的操作，identify 是最早只剩一种的操作。obstruction 列出让各尝试仍有歧义的回复。补证未算完时 extra_complete 为假，不能据此声称证据已经最少。工具返回 3 时检查预算和范围。不要把模型内可区分性当成政策本身正确的证明。

若只能在一场中得到部分答案，但业务方能对同一套政策反复举例，可用以下命令另开纸面演练。换一个场景会保留同一隐藏政策。换人、跨版本或实际不可重置的行为不适用。先看来源里的 blockers，再给人看 next.md。试演选项只用于重放。真实自由回答要按[逐轮确认](discovery.md)保留原文和版本，未回答就停在本题。

```powershell
python -I -B -X utf8 scripts/rehearse.py case-a/study.json --premise "同一答题人可以按同一规则再举一例" --out again.json
python -I -B -X utf8 scripts/belief.py again.json --out another
python -I -B -X utf8 scripts/ask_policy.py another --out first
python -I -B -X utf8 scripts/ask_policy.py another --path 1 --out branch
```

## 从完整矩阵开始

默认按事实核对，只问当时看到了什么，没看到就保留多种可能。确定是业务方可选的政策时才给 ask_policy.py 加 --decision。即使开启，若同一政策也可能出现多个回复，仍按观察处理。branch.json 中 kind 标记 observation 或 decision。两种都不自动成为事实或授权。

用 `belief_matrix.py mapping.json --out visible.json` 从第六版完整矩阵抽取观察，再对 visible.json 运行 belief.py。mapping.json 与引用的矩阵文件放在同一目录树内。

- name、scenario 写问题与共同场景。policies 的每项写 file、sha256、class、history、initial。initial 是初态的字段值筛选，按假说分别列全，不能假定观察者知道它。可加 before 数组，按顺序写 op 和 input，表示此前可能发生的未观察事件。保留所有相容的上下文及非确定结果。
- actions 每个操作写 op、input、text、reply。input 只列可控制的上下文字段。reply 对 allow 和 deny 分别写人能看见的文字。observe 按状态字段列出原值到可见文字的映射，隐藏字段不写。初始可见信息必须相同。选取的可控输入要完整、不重叠。omitted 逐个注明本次排除的操作与原因。
- 完整矩阵仍可能有业务阻断。务必检查 provenance 中的 blockers、原始反例和假设。已违反硬约束的候选排除并解释原因。仍待确认的主张单独给出条件结论。不要将反例或预算不足带入正式合同。

## 多人领取与中断恢复

按[书与借阅卡](../assets/uncertainty/pair.json)和[先验记录](../assets/uncertainty/pair-prior.json)分别建模外部生效、保存、回执、重送、中断、恢复、等待、人工核实和双方领取。检查领取事件次数、当前所有权和恢复能力，不能只看最后一个布尔值。时限只约束写明的阶段。人可能一直不来，等待可形成无限循环。

`recovery_cut.py recovery.json --out starts` 用原矩阵的 file、sha256，按可见字段 visible 及可见筛选 when 分组。name 和 premise 写明角色和观察限制。operations 写全动作名称。blocked 列出须暂停的动作。classes 每项写 where 的字段等值条件与 class 归属。evidence 每项写 action、basis 及可信凭据能揭示的 fields。将生成的每份 cut 文件交给 belief.py。

若同样的记录支持不同真实归属，保留两段历史。暂停发放和不可逆更正，登记待核，逐项核实同一笔、同一版本的独立最终记录。部分转交还要核对继续办理的授权。冲突或过期时保持待核。核实后才允许一次性结清，保留原凭据、核实依据与回执。证据类型和可靠性都是前提，无法从模型证明它们在现实中存在。
