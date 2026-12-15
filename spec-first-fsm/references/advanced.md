# 从业务原话到组合推演

按需要读取对应一节。小问题用纸面状态表即可。要让别人复核冻结依据，先记录原话。命令相对技能目录，示例的输出目录不能已存在。

## 建模前先留一份业务记录

从[双文档原句](../assets/advanced/docs-shared/brief.json)看格式。先给出业务原文和可被反驳的预期，再写模型。以下演示假定先只有原句可见。

```powershell
python -I -B -X utf8 scripts/prior.py assets/advanced/docs-shared/brief.json --out work/docs-prior
```

- basis 记录业务出处。contact 取 unseen 或 exposed，描述建模者是否已经接触实现。后者仍可条件推演。
- sources 中每个独立承诺标明 requires。predictions 用目标编号关联 source 和 require，再写 expect 与 challenge。比如“甲获批不影响乙。只批准甲，立刻让乙提交发布请求”。同一类要求涉及两个身份时分别记录。
- 明确提出允许条件是否穷尽。若原话只有“未授权都拒绝”，提出一次同人重复请求。拒绝和返回原结果都说得通时，缺的是一项授权决定。保留 questions，候选前提用 assumed，不能直接照抄示例里的兜底拒绝。
- 摘要只能用于核实内容一致。它无法证明记录时间、来源可信度、文字到谓词的忠实性。尽量分开交给建模者和观察采集者，保留原材料。

然后写[模型](../assets/advanced/docs-shared/model.json)，沿用[基础格式](model.md)的语法。用相同的 name、version、scope、sources、questions。每个目标的编号、量词和上游来源都要与预期相符。

```powershell
python -I -B -X utf8 scripts/spec_only.py assets/advanced/docs-shared/model.json --prior work/docs-prior/prior.json --out work/docs-analysis
```

这个例子有越权反例，预期返回 1。需要冻结且业务条件已确认时才追加 `--freeze`。第三版扩展目标缺少 prior 只能分析。纯基础目标也可主动绑定先验记录，生成第三版快照。未绑定的基础模型保持第二版格式。旧锁无需重算。

## 多对象、多模块

用 projection 回答“分开能办的事，组合后许可和结果是否相同”。先写一份独立 local 模型，给它自己的来源、变量、允许和拒绝、初态与入口要求。不得通过截取大模型的实际结果来填写。再在组合模型中为每份对象写 views。

- select 只读请求上下文，每个请求必须恰好归于一个对象。state 把局部字段名对应到组合字段名，值域相同。operations 从组合操作名映到单片操作名。
- inputs 的每个键是局部输入名。field 取组合上下文的字段名，values 按组合上下文声明的取值顺序逐一翻译。示例中，对甲来说三人依次为本人、他人、审阅人，对乙则为他人、本人、审阅人。
- 先核两边的初态投影。逐个可达的组合请求查许可和全部投影后继集合，另查其他对象的操作是否改变该片。局部可达组合找不到对应请求也要说明。输出中包含局部模型的完整矩阵。最短差异按初态到请求前的步数选择。
- 这里要求完全等价。共享配额确实应当改变许可时，把配额也放入局部契约。跨对象转账这类同时改变两个对象的原子动作需单独建组合操作，不能靠此处的单对象隔离要求判断。

[共用批准](../assets/advanced/docs-shared/model.json)中可以把乙的批准用于甲。[按文档核对](../assets/advanced/docs-bound/model.json)排除了这条路径。即便单步投影吻合，[共用处理时间](../assets/advanced/pair-busy/model.json)仍可能打破总期限。

## 中断和重发放进同一窗口

window 继承[交错计划](progress.md)的 plans、where、observe。每个参与者保持自身顺序，不同参与者可以交错。起点是所有满足 where 的可达状态。用独立字段记录外部实际交付量、持久记录、每个任务看到的临时回执和最终答复。

- always 从窗口起点开始每步都要成立。finish 只检查最后。拒绝不改状态，仍消耗一个计划步骤。require_accept 为真时任一拒绝都是违例。失败后不再执行的分支应显式建模，计划没有隐含的中断语义。
- 计数包含每个允许结果。安全违例、缺少回执、请求被拒可能出现在同一运行，不能相加。未知前缀不能作通过证据。串行等价是另一种要求，需要时另加 serial。
- [凭缓存发货](../assets/advanced/retry-race/model.json)、[只修重复交付](../assets/advanced/retry-lost/model.json)、[同时修回执恢复](../assets/advanced/retry-replay/model.json)使用完全相同的三条任务序列。明确写一次重启表示在这个窗口里恰好一次。需要检查零次和多次时分别给出相应模型。

## 时间单位与截止

deadline 里的 where 和 target 描述开始计时和第一次完成。unit 写清单位，limit 为非负整数，包含端点。durations 必须为每个 allow 分支列出非负整数闭区间，包含看似瞬时的分支。control 只放操作者确能选择的上下文。只有“所有允许执行按时达到目标”是这个目标的硬性要求。

1. 先确定时间是不是可以直接相加。这里按串行无间隙计算，每个结果独立地取本分支的任一时长。排队、外部等待和同步要显式表示。若结果由耗时决定，拆成不同的分支，或让时钟成为状态。拒绝请求、沉默和调度器不会暗中消耗时间。
2. possible 给每个起点最有利路径所需时间，再取各起点的最大值。strategy 在操作者选命令、外部选剩余输入和结果的协议下求最坏保证。控制不了调度时不要拿这一行作承诺。inevitable 才覆盖一切获准路径。数值为空表示没有有限保证，不能解释成零秒。
3. 求最优策略时按时间、步数依次比较。零耗时自环也不能证明完成。任意执行会终止时，按终止步数的层次从目标倒推最坏时长。超限则给首次跨过期限的最短前缀，从 where 计步。存在停滞或循环时先给出非终止见证。
4. [等于期限](../assets/advanced/time-bound/model.json)和[超过期限](../assets/advanced/time-late/model.json)的步数上界相同。[超时结案](../assets/advanced/time-expire/model.json)用两个目标区分结案和送达。[回执重建](../assets/advanced/joint-slow/model.json)演示固定窗口和任意获准执行的双重要求。时间目标遍历实际允许关系，不会自动套用 window 的计划顺序。

## 规模控制和复查

[estimate.py](../scripts/estimate.py) 只读声明，在枚举前估算完整域的规模，并列出使后继最多的分支。交错排列数按固定任务顺序计算，不乘起点和每步的不确定结果。候选上界不含诊断、路径搜索和递归单片成本。没有警告也不等于能够完成推演。

```powershell
python -I -B -X utf8 scripts/estimate.py assets/advanced/joint-slow/model.json
```

完整枚举器继续用 Python 标准库。大型模型查具体反例时可用[Z3 与显式搜索](solvers.md)。先估原始状态数，再乘上下文和分支数。只保留影响授权、结果、时长或观察的区别。针对单个业务问题选择最小域，保留共享身份、资源和边界。预算超限只说明尚未算完。

- 每类写集只检索未写字段相同的合法后继。允许却无结果时才扩大查找遗漏的联动字段。各域 search 下的 full_scan 是逐规则扫描所有合法状态的候选数，candidates 是按写集索引后的数量，diagnostic_visits 是额外诊断次数。
- window 合并起点、当前状态、各任务进度、历史违例、拒绝与串行顺序信息相同的前缀。保留出现次数和一条最短见证。search.expanded 与 represented 分别给实际展开量和对应的原前缀数，包含起点。
- 仍需列出全部合法源、上下文与操作组合。大量独立变量、共享大写集或长窗口仍可能超出预算。不要只挑最顺利的执行或删去共享字段使分析通过。
- 技能维护使用 [advanced_check.py](../scripts/advanced_check.py)。例如 `--case window` 只核对窗口，已有演示加 `--existing 路径` 读取记录。可选 projection、window、deadline、joint、handoff、guards。guards 需要已有演示，临时修改输入检查阻断行为。示例复用固定的合成观察，不得拿来为真实项目自动套用旧证据。
