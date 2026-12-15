# 部分履约以后，谁还可以办什么

## 一起办理的东西进度不同怎么办

先试一个普通人会遇到的例子。两件一起办，第一件已进入下一阶段，第二件还没有。别人只想改第二件。分别按单件和按整笔解释前提。**数量怎么算、进度算谁的、谁可以改、出示什么凭据**是四个不同的决定。能部分退款不意味着同一单里已经开始处理的另一件会被撤回。

若每件有明确的阶段，用 [item_scope.py](../scripts/item_scope.py) 把一个对象的动作放到同笔的两个对象上，自动找出按件和按整笔判断会分开的最短前缀。

```powershell
python -I -B -X utf8 scripts/item_scope.py assets/premises/laundry.json --out mixed.json
```

参照[同一订单的两件衣服](../assets/premises/laundry.json)。写出单个对象的初态和各动作允许的旧态到新态的 changes，先不填写按整单还是按件。local 为真仅用于已确定按件判断的动作。promises 记录在当前假设下必须至少存在一条路径的目标组合和理由。observations 中每条写 id、quote、trace 和最后一步是否可办 allow。trace 每步写动作和对象序号 0 或 1。两种判断都只更新目标件，按整笔判断时两件都须具备该动作的条件。

看 scenes 中的 trace、if_local、if_group。所有仍自由的其他前提取按件判断。看到 depends_on_local 时先核实它依赖的选择。blocked_by_promises 列出会使已承诺的结果彻底无法达到的整笔规则。示例里若第一件开洗就挡住第二件开洗，店家将无法洗完已收下的两件。先剔除这类误导，再问用户是否允许撤另一件。如果两件必须同时更新或有人能插队，需扩展到组合模型。这里不判断所有规则组合、任何调度下的保证或三件以上的阈值。

## 两种动作消耗同一笔份额

两种办理方式都可能消耗同一笔份额时，先假设每次都已成功办结，调查剩余部分还能做什么。先核对这些动作是否真的共用同一份额度。例如选中、领活、交付可能只是同一份工作的不同进度，直接相加会凭空少掉两份。此时应分阶段建模。

```powershell
python -I -B -X utf8 scripts/unit_scope.py assets/premises/pass.json --out pass-result.json
python -I -B -X utf8 scripts/unit_scope.py assets/premises/retouch.json --out limit-result.json
```

## 只写动作，不预设争议点

参照[共用额度](../assets/premises/pass.json)和[超出包含量](../assets/premises/retouch.json)。source 保留完整原话。quantity 为数量原文，count 为换算的总量，unit 为一份的含义。每个 actions 项含原话 quote、动作 verb、是否必须一并办理 granularity。unit 指允许按份申请，all 指明确要求一次处理全部剩余，open 指尚不清楚。credential 填某种动作使用的**原**凭证引文。extra 只在套餐包含量可能是软上限时写一个动作名，试同一动作刚好用完再多一份的情形。明确不可超额时不加。

observations 中可记录明确得到的结果。每项给 id、原话 quote、trace 和末步是否可办 allowed。trace 是动作名与正整数份数的二元组序列。每步只能在同一总量下解释，不要把预测填成观察。某一步后原凭证失效不一定意味着余量作废。需要确认新凭证、身份、转手或兑现条件时，另建动作并保留当前结果的限制。

## 从短场景到一句话

程序尝试整笔办理、局部办理后另一项能否再用、持原凭证能否继续、是否可以多办一份。在所有仍与观察相容的组合内，direct 为只改一个条件的最短差异。两边执行相同的成功前缀，最后一步分出能办或不能办。before 和 after 按 order 给出各已办量。requires_prefix 为真时，须先确认前面的动作确实可办。拒绝后原状态不变。数字是解释的种数，不是概率。

先看 trace 相同的多条分歧。不能持原凭据办理和剩余额度消失对现场可能表现一样。按现场可分辨的后果合并追问，别把内部理由当成独立事实。不能单独翻转的轴列在 not_isolated，可能已经排除、目前不可观察或与其他轴绑定。coupled 列出某些只有同时变更多个前提才分得开的例子，不保证穷尽成组解释。

退出 1 说明没有模型符合现有观察，检查单位、动作和假设。退出 3 说明超出范围或预算。程序只覆盖单一总量、同质份额、单调办结和明确可见的拒绝。超额仅多试一份。分时生效、欠款、交换、临时占位或凭证补发须单独处理。
