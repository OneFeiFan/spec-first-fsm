# 交接前后，什么东西应该一样多

四卷档案，两只周转箱，每箱封两卷。阅览室签收一箱，开箱后登记了一卷。**另一卷去哪儿了？**

先保留独立的[调阅约定](../assets/places/archive.claims.json)。再看[转运模型](../assets/places/archive.json)和[故意少记一卷的写法](../assets/places/archive-loss.json)。两份模型都能推出两条非负守恒关系。少记的版本把阅览室收到的每卷原件按两卷计，账面照样能平。只有拿“每卷算一卷”去审计，才能发现开箱那一步违约。

## 从例子开始

在技能目录执行。只需 Python 3.10 或以上版本的标准库。把输出写到新目录。

```powershell
python -I -B -X utf8 scripts/place_invariants.py assets/places/archive.json --expect assets/places/archive.claims.json --rays --reach --out archive-ok
python -I -B -X utf8 scripts/place_invariants.py assets/places/archive-loss.json --expect assets/places/archive.claims.json --rays --reach --out archive-loss
Get-Content -Encoding UTF8 archive-loss/scene.md
```

第二条命令应退出 1。按“库房封装 → 运输交接 → 前台签收 → 阅览室开箱”走四步，库里还剩两卷，阅览室只记一卷，合计从 4 降至 3。库内空箱和待返箱合计仍为 2。报告定位到模型写入，实际有没有丢失要核对原始记录。

| 要回答的问题 | 选项和证据 |
|---|---|
| 单看写法能推出哪些等式 | 默认求有理零空间的一组基 `basis`，系数可以有负数。各起点分别列出加权总量 |
| 哪些关系全用非负权重，且不能再去掉任一位置 | 加 `--rays`。算完后 `rays` 列出全部非负最小支撑方向，每条取最简整数比例 |
| 哪个原始分支违反了已有业务约定 | 加 `--expect`。`claims` 记录要求与起点差异，`columns[].changes` 列出该分支使各项总量改变多少。未通过条件的分支也检查 |
| 这种写法能实际走到吗 | 加 `--reach`。从全部起点广度优先搜索。对发生差异且可达的分支，`witness` 给出一条动作数最少的路径、起点下标及最后一步前后的完整计数。下标从 0 起 |

先读 `scene.md` 中的一处具体差异，再按需打开 `invariants.json`。一条分支即使走不到，仍可能破坏结构等式。只有全部可达标记遍历结束，才能将未触发的分支标为 `unreachable`。预算中断时，已经找到的见证可以保留，其余没有查明的分支仍是 `unknown`。

## 换成自己的业务

先选资源和边界。档案可以入库、损毁或移交外部时，应明确哪些存放点仍计入总量，哪些操作本来就允许变化。不要为了平账补一个没有依据的“其他”位置。

- 普通加权 Petri 网用 `kind` 为 `petri-1` 的 JSON，结构见[示例](../assets/places/archive.json)。`places` 是互异的位置标识，`starts` 每项写全非负整数计数。`transitions` 中每个动作的 `consume` 和 `produce` 用非负整数写明取走和放回的数量，省略表示 0。必须同时满足全部消耗，扣除和产出作为一个原子动作。先取再放回同一件仍要有这件。重置、禁止弧、带身份的令牌和动态写入不在此格式内。
- 也可以直接传入[同类计数模型](composition.md)，如 [small.model.json](../assets/networks/small.model.json)。每个分支都有固定 `delta`，可达搜索沿用 [count_network.py](../scripts/count_network.py) 的守卫与定义。破坏计数分组前提的原始写入记入 `invalid_writes` 并拒绝执行。值域溢出在可达搜索时阻断并保留路径。这里不检查 `safety`、目标、可见性、耗时或策略，也不用它们把分支过滤掉。这些义务仍交给原工具。
- 业务预期独立成文件。每项 `source.kind` 取 `user`、`contract`、`proposal` 或 `demo`，`text` 记录对应原话。`weights` 用非全零整数标注各位置的单位，未列位置权重为 0。可用负权重表达“入场人数减占用座位数应不变”。若另有固定总量，填 `total` 并检查所有起点。未填时只要求每个起点各自守恒。程序无法验证出处是否独立，也不会把提议变成决定。

**守卫成立，写入仍可能失败。** 计数模型若在空位为零时还允许减一，`reachability.invalid_write` 记录到达该步的路径、越界字段和拟写入的值。`steps` 的最后一项是失败的尝试，`after` 不计入可达状态。若未见该分支成功执行，`enabled` 标为 `guard_reachable`。若它在另一条路径上已经成功，保留原有的 `reachable` 与见证，另列本次失败记录。

这里只用计数规则和守卫，调用 `rules(..., with_scope=False)` 跳过与守恒无关的组合数、排列数和位数计算。计数工具自身仍默认计算这些规模数据。

数量相同仍可能交错人。甲、乙各有一卷，归还时对调，卷数和箱数都能对上。涉及归属、版本、先后或时限，另用[带身份与动作的模型](proofs.md)检查。所有结果都不签发冻结记录。

## 计算范围与未决

令每列为一次动作的产出减消耗，组成关联矩阵 C。若对每列都满足 `xᵀC = 0`，则从标记 m 执行任一允许动作后，`xᵀm` 不变。沿路径逐步应用即可。反过来，守恒关系无法单独证明某一标记可达。参见 [Petri 网教程的第 29 张讲义](https://www2.informatik.uni-hamburg.de/TGI/PetriNets/introductions/pn2000_introtut.pdf#page=103)。

[计算脚本](../scripts/place_invariants.py)用分数消元，逐向量清分母、除公因数，再代回每一列复核。基张成所有有理线性守恒关系。要找非负关系时，直接丢掉带负数的基向量会漏解。

若零空间维数是 q，非负最小支撑向量的零坐标在该空间里恰好留下一个自由度。否则可沿另一个独立方向微调到某个正坐标刚好为零，得到更小支撑。脚本枚举 q−1 个独立零约束能确定的直线，保留能取非负方向的直线并去重。q 为 0 时没有非零解。结果描述非负锥的极射线，不保证所有整数解都能用这些向量的非负整数倍相加得到。参见 [Müller 与 Regensburger 对最小支撑与极射线的说明](https://www.frontiersin.org/journals/genetics/articles/10.3389/fgene.2016.00090/full)。

`--rays` 可能遇到组合爆炸，`--reach` 在无界网中可能一直产生新标记。默认工作预算 `--work 2000000`、计算时间 `--ms 15000`、可达标记上限 `--states 10000`。预算按计算步骤协作检查，文件读写和进程启动另计。部分精确整数运算设 4096 位二进制保护限额。

| 退出码 | 含义 |
|---|---|
| 0 | 已完成请求的范围。没给预期时只发现候选，不能声称业务通过 |
| 1 | 起点或原始分支与给定约定不符。是否可达看单独记录 |
| 2 | 输入无效、语义不支持、可达写入越界或文件读写失败 |
| 3 | 未决。查 `reason` 和 `complete`。缺少 `rays` 不能解释为没有非负关系 |

`model` 和 `expect` 记录输入内容摘要，`engine` 记录脚本及依赖的文件摘要。`seal` 是剔除该字段后整份报告的摘要。摘要不能鉴别来源或证明业务批准。

维护仓库里的 `tools/test_places.py --existing 记录目录 Places.test_archive` 可核对该目录下 `archive/invariants.json` 和 `archive-loss/invariants.json` 两份现有记录，不重算示例。只接受同一模型、同一预期、当前脚本及依赖的完整报告，要求启用 `--reach --rays` 且三项预算均为默认值。缺失版本摘要、依赖已改变或选项不同的报告仅供历史查阅。
