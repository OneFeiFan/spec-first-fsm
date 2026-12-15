# 谁在推演，谁在计算

读到“复核以后能装车”时，助手需要弄清“能”在这里承诺了什么。把可能的解释写进模型后，程序才能回答另一个更窄的问题。**有没有一串相同操作，让两套解释给出不同结果？** 拣货例子只需两步。这个分工也决定了错误可能从哪里来。

## 运行时有哪些部件

```mermaid
flowchart TD
    A["用户原话和独立需求材料"] --> B["助手保留原句，提出候选解释"]
    B --> C["JSON 中的实体、动作、条件和目标"]
    C --> D["Python 枚举、推导、搜路径"]
    C --> E["按需要调用 Z3 检查约束"]
    D --> F["候选差异、反例或未决原因"]
    E --> F
    F --> G{"业务含义明确吗"}
    G -->|还需选择| H["给当事人看一个具体场景"]
    H --> A
    G -->|已确认| I["按要求验证、冻结并交接"]
    I --> J["获授权后与实现和运行记录比较"]
```

Codex 读取 [SKILL.md](../spec-first-fsm/SKILL.md)，根据当前问题组织材料、选择工具、运行命令并解释结果。脚本按需启动。各条命令读取自己的输入，通常写出 JSON 供后续程序核对，并生成 Markdown 供人阅读。没有后台服务自动监视项目。

| 任务 | 由谁完成 | 依赖和边界 |
|---|---|---|
| 保留原句、拆清主语和例外 | 助手配合 [inquiry.py](../spec-first-fsm/scripts/inquiry.py)、[reply_review.py](../spec-first-fsm/scripts/reply_review.py) | 扫描措辞和核对引文只能提供线索，助手还要判断语义 |
| 找遗漏的方向、从样例推导前提 | [junctions.py](../spec-first-fsm/scripts/junctions.py)、[premises.py](../spec-first-fsm/scripts/premises.py) | 这两项用 Python 标准库，先由助手提供关系或动作的含义 |
| 检查可达行为，比较两个候选 | [spec_only.py](../spec-first-fsm/scripts/spec_only.py)、[contrast.py](../spec-first-fsm/scripts/contrast.py) | 使用声明式输入或已有的完整矩阵，比较时要保持起点和操作一致 |
| 核对逻辑约束、策略和终止性 | [prove.py](../spec-first-fsm/scripts/prove.py)、[proof_matrix.py](../spec-first-fsm/scripts/proof_matrix.py) | 完整证明入口使用 Z3。只查一定深度的反例可另用 [dual.py](../spec-first-fsm/scripts/dual.py) |
| 核对 JS 与 TS 工程 | [source_flow.mjs](../spec-first-fsm/scripts/source_flow.mjs)、[local_coverage.mjs](../spec-first-fsm/scripts/local_coverage.mjs)、[runtime_link.py](../spec-first-fsm/scripts/runtime_link.py) | Node.js 加载指定的 TypeScript 编译器分析源码，用 V8 Inspector 观察获准执行的产物。仅做需求推演时用不到 |

公开 v12.7 的技能目录有 257 个文件。本地研究快照 `66507ff` 的技能目录有 380 个文件，含 114 个 Python 脚本和 5 个 JavaScript 工具。Python、Node.js 和 Z3 环境单独准备。这里没有训练新的语言模型。业务里的小模型由事实、关系、动作、可见结果和候选规则构成。

### 哪些答案可以由程序提出

助手先判断原文中的“人”“团”“谱”是什么关系。给定关系和正反例后，[关系归纳](../spec-first-fsm/references/join-rules.md)可以自己找出“必须同团”和“可以分属两团”的分歧。缺少具体事实时，[属性探索](../spec-first-fsm/references/attributes.md)保留多种补全结果。连当前事实都一样却必须有不同后果时，[记忆学习](../spec-first-fsm/references/memory.md)会尝试区分更早发生的事。

有些前提连原文都没提。遇到“登记场次，检查撞期”，脚本会试着引入“已登记、还未敲定”这一步。这个猜想来自人工设计的检查方法。[区间调度](../spec-first-fsm/references/intake-effect.md)能算出在哪一种排期中，两种做法给出不同提醒。判断现实里究竟允不允许暂排，仍要找实际经手人。

## 从原话里找出一个能计算的问题

### 关系与组合

一张成员表可以用关系 `R ⊆ 账号集合 × 店铺集合` 表示。先让两条记录共用一个账号，得到“一人两店”。再让它们共用一家店，得到“一店两人”。第一种适合检查换店后身份是否跟着变，第二种适合检查两人的决定能否互相覆盖。

如果两个动作都用到同一条关系，至少一个会改它，程序会同时列出两种办理顺序。合档后用旧号码找人，和先找到人再合档，检验的是不同承诺。这些只是[检查方向](../spec-first-fsm/references/junctions.md)。能否发生，还要找到从允许的起点走到这里的路径。

### 从正反例归纳前提

拣货例子限定每个动作的前提是若干条件同时成立。算法先找出所有成功样例都满足的条件，再要求每个拒绝样例至少违反其中一条。接下来用广度优先搜索，从短到长尝试动作序列，排除不能重放前缀的组合。

如果两套做法都能解释已知例子，程序就找出双方第一次会作出不同决定的场景。[实际记录](records/warehouse-result.json)里的 `allow_trace` 和 `deny_trace` 可以逐步对照。这里的“最短”按动作次数算，未必是耗时最少或现实中损失最大的一次。

如果输入里根本没有货物类别，就无法靠精确计算得出“冷链货必须复核”。一旦两个看起来相同的订单必须得到不同结果，就应回头检查缺少的事实或历史。[split_cases.py](../spec-first-fsm/scripts/split_cases.py) 能在给出的候选字段中寻找足以区分现有样例的最小集合。

## 有限状态机怎样检查规则

把待发布文章记成两个事实，文章所处阶段和当前内容有没有获批。文章批准后改了一个字，页面可能仍写着“已批准”，新内容却没有获批。只盯着页面阶段就会遗漏这个状态。

| 步骤 | 阶段 | 当前内容已获批 | 如果现在发布 |
|---|---|---|---|
| 最初 | 草稿 | 否 | 拒绝 |
| 批准后 | 已批准 | 是 | 可以发布 |
| 改稿后仍沿用旧阶段 | 已批准 | 否 | 只看阶段可能错放 |
| 改稿后回到草稿 | 草稿 | 否 | 重新批准前拒绝 |

对照[沿用旧阶段的模型](../spec-first-fsm/assets/approval-stale.json)和[改稿后退回草稿的模型](../spec-first-fsm/assets/approval-fixed.json)。这两份文件是教学输入。

**显式算法**列出有限变量的取值组合，检查初始条件、合法状态、各操作的允许与拒绝、后继及应保持不变的字段。把状态看成节点，把成功动作看成有向边，就可以向前找可达状态，或从某个结果反查可能的来源。合法、可达和必然发生是三个不同判断。

**符号求解**把规则写成逻辑公式。若业务要求“只能发布当前版本确实获批的文章”，可以尝试同时满足以下条件。

```text
从允许的起点能到达当前状态
且 此刻允许发布
且 当前内容没有获批
```

Z3 找到一组满足条件的取值，就有了候选反例。若完整编码的有限问题无解，结论只覆盖编码过的范围。有界查询只查到第十步，就不能排除第十一步。超时、预算耗尽和编码不支持也不能当作通过。

[完整证明流程](../spec-first-fsm/references/proofs.md)还会从两个方向核对枚举表与逻辑表达式，既检查表里是否多了规则不允许的行为，也检查是否漏掉了本来允许的行为。两边共享同一套业务定义，算得一致也可能一起漏掉某项现实条件。

### 为什么还要检查公理本身

如果直接宣布“所有已发布的东西都已获批”，再把相反状态过滤掉，错误的发布动作就可能从结果里消失。[公理审查](../spec-first-fsm/references/axioms.md)会检查原始初态和动作后继，并可用独立给出的业务场景核实规则有没有过严。涉及循环定义时，需要指明输入、输出和定义方向，才能问每组输入是否恰好对应一个解。

## 时间、控制权和信息不足

同一台水泵要给 38 个区域浇水，每区 10 分钟。其中一个区可能缺水，恢复需 2 分钟。只有师傅能取消那个区的任务。

若把取消权也给调度程序，它能先取消这一区，余下只需 370 分钟。按真实的角色分工，程序不能替师傅取消，必须为 38 × 10 + 2 = 382 分钟做准备。**少算了 12 分钟，原因在于赋错了决定权。**

在[策略与进度计算](../spec-first-fsm/references/progress.md)中，要分别回答四个问题。

| 要求 | 要证明的事 |
|---|---|
| 有机会完成 | 至少有一条路能到目标 |
| 可以保证完成 | 操作者有一套策略，能应付模型允许的外部结果 |
| 一定完成 | 每条允许的最大执行都能到达目标 |
| 流程必停 | 所有执行都会停。停在失败状态也算停 |

如果操作者看不到水位，两个真实状态可能看起来一样。此时要对所有无法区分的状态选一个共同可用的动作。参看[部分可观察条件下的处理](../spec-first-fsm/references/uncertainty.md)。

同类对象的权利、动作和目标相同时，可以尝试按数量合并。一旦各人有不同期限、优先级或恢复资格，就需要拆组。能否分解取决于模型结构，不能为了算完删去真实依赖。

## 涉及哪些学科

| 学科 | 在这里解决的问题 | 代码入口 |
|---|---|---|
| 集合论、离散数学与组合数学 | 哪两端构成关系，能组合出哪些状态和顺序 | [关系检查](../spec-first-fsm/scripts/junctions.py) |
| 数理逻辑、可满足性与 SMT | 多条限制能否同时成立，反例是否存在 | [符号编码](../spec-first-fsm/scripts/symbolic.py)、[公理审查](../spec-first-fsm/scripts/axiom_audit.py) |
| 图论、自动机与模型检测 | 哪些状态可达，最短反例在哪里，流程会不会循环 | [矩阵证明](../spec-first-fsm/scripts/proof_matrix.py) |
| 归纳推理、约束学习 | 有哪些前提能同时解释成功和拒绝 | [候选前提](../spec-first-fsm/scripts/premises.py) |
| 形式概念分析、归纳逻辑编程 | 哪些条件总是一起成立，哪几条关系要指向同一对象 | [属性探索](../spec-first-fsm/scripts/attribute_explore.py)、[关系归纳](../spec-first-fsm/scripts/join_rules.py) |
| 主动学习、决策树与动态规划 | 能否用更少的查证成本确定一个结果 | [选题](../spec-first-fsm/scripts/question_cost.py)、[查不到的分支](../spec-first-fsm/scripts/missing_strategy.py) |
| 线性代数与 Petri 网 | 能从转交动作中找出哪些守恒式，单位和业务约定是否相符 | [不变量](../spec-first-fsm/scripts/place_invariants.py) |
| 归纳证明与良基关系 | 不能展开整张矩阵时，如何证明安全、停止或最终完成 | [PDR](../spec-first-fsm/scripts/pdr_check.py)、[进度检查](../spec-first-fsm/scripts/progress_check.py) |
| 博弈与离散事件控制 | 自己能做哪些决定，外部改变计划后还有没有保证 | [控制权](../spec-first-fsm/scripts/control.py)、[部分观察](../spec-first-fsm/scripts/belief.py) |
| 并发理论与算法复杂度 | 操作交错是否改变结果，能否合并同类对象 | [组合检查](../spec-first-fsm/scripts/compose.py)、[计数模型](../spec-first-fsm/scripts/count_network.py) |
| 程序分析与软件工程 | 哪些调用真的执行过，变更后哪些结论仍成立 | [运行位置](../spec-first-fsm/references/flow.md)、[变更影响](../spec-first-fsm/scripts/trace_impact.py) |

这里用到的是有限领域里的具体算法。部分模型可以精确求出指定问题集合里的最小最坏成本。开放访谈中的新想法、改口、问题难度和真实耗时没有这样的保证。对时序性质的证明也只覆盖相应入口支持的表达。参见[已做的对照与限制](research/methods.md)。

[返回首页](../README.md) · [实测与边界](evidence.md) · [维护指南](../CONTRIBUTING.md)
