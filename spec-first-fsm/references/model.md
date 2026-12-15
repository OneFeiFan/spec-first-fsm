# 有限模型输入和求解

完整枚举器要求 Python 3.10+，只用标准库。需要用 Z3 比较同一模型时另见[双后端查询](solvers.md)。命令中的脚本路径相对技能目录。运行时把模型和输出都放在用户指定的独立工作目录。使用绝对路径可以防止和目标项目混在一起。

```powershell
python -I -B -X utf8 scripts/spec_only.py assets/review.json --out work/review-draft
```

分析只读这一份 JSON 和检查器自身。`--out` 指向尚不存在的目录。先读 `report.md`，再按需查看 `analysis.json`。明确需要冻结时，用同一命令附加 `--freeze`，改用新的输出目录。通过时生成 `model.lock.json`，内含输入、完整矩阵和规范摘要。保留原快照。摘要供校验内容一致性，无法代替业务确认或证明来源独立。

## 最小组成

直接复制 [示例输入](../assets/review.json) 作语法参考，换成真实业务材料。键名和各类编号使用标识符，编号不能重名。JSON 对象的键不能重复。示例中的 `S5` 明确规定其他操作一律拒绝，其他项目不能照抄该约束。

| 字段 | 写法 |
|---|---|
| name、version | 非空字符串。更改前提时另给版本 |
| scope | inside、outside 两段文字。说明操作是否原子、对象数、上下文、未建模的时间和副作用 |
| sources | S 编号到 kind、text，可选 requires、assumed。kind 取 user、product、domain、contract。text 写出处及业务原句。requires 为承诺类型数组，assumed 为 true 时只能推演。来源可信度需人工复核 |
| relations | R 编号到 from、meaning、vars。from 引用 S 编号数组，vars 列出承载关系的状态变量 |
| state、context | 变量名到同类型、非空、无重复的整数、布尔值或字符串枚举。无上下文用空对象。枚举字符串不能用 $、@、^ 开头 |
| initial | from、test。对合法状态限制初态。要表达唯一初态就给足约束 |
| invariants | I 编号到 from、test。若确实只有操作约束，可用空对象并解释。各条独立写，避免把所有规则挤成一条 |
| operations | 操作名到分支数组。成功、拒绝、待决独立写，缺失组合自动保留为待决 |
| goals | 目标编号到 from、kind、target 等字段，至少一条。业务目标要能独立于操作描述接受质疑 |
| questions | 未决业务问题的字符串数组。非空阻止冻结 |
| small 或 finite_reason | 二选一。small 在 state 或 context 中替换部分变量的取值为真子集，其余继承完整域。已涵盖声明对象的全部有限取值时用 finite_reason 说明封闭性 |

除关系外，from 可以引用 S、R。目标必须直接引用带对应 requires 的 S，见[目标与交错](progress.md)。旧输入缺此项可分析但不能冻结。未引用的来源或关系会报错，防止只把事实列出来却没有考虑它们。没有确认的假设写入 questions，需要比较候选时分别建立草案。

## 操作与表达式

每个分支都写 `id、from、when、decision`。decision 为 allow、deny、open。allow 还需要 writes 和 post。writes 是允许变化的字段名数组，未列出的字段强制保持。post 是目标必须满足的谓词。可设 many 为 true 表示产品明确接受多个不同结果。effect 默认 change，表示必须改变至少一项状态。same 表示只读，写集一般为空且 post 为 true。either 表示业务明确允许幂等。effect 用来检查求出的结果，不会自动排除有问题的后继。

以下分支只指定目标阶段，关联字段由关系共同决定。

```json
{"id":"A1","from":["S2","R1"],"when":["and",["eq","@role","author"],["eq","$phase","draft"]],"decision":"allow","writes":["phase","pending"],"post":["eq","^phase","review"]}
```

表达式用前缀数组。`$phase` 是当前值，`@role` 是请求上下文，`^phase` 是候选后继值。其他字符串为字面值。状态谓词只用 $，when 可再用 @，post 可以用全部三种引用。

- 布尔值用 and、or、not、implies、iff。
- 同类型判断用 eq、ne、one_of、distinct。one_of 后依次写待测值和候选值，distinct 检查所有值互异。
- 整数比较用 lt、le、gt、ge，运算用 add、sub。count 数出参数中成立的布尔谓词个数。
- 不支持 Python 代码、外部查询和隐式类型转换。

## 目标与结果

| kind | 判定范围 |
|---|---|
| reach | 至少一条从初态到 target 的路径 |
| avoid | 没有从初态到 target 的路径。若目标本身与不变量矛盾，只能说明这种状态被定义排除 |
| recover | 另写 where。每个满足 where 的可达状态都有路径到 target，需至少一项真实的恢复义务 |
| entry | 另写 where 和 via 操作名数组。where 可以同时限定来源状态和请求上下文，如审阅中且角色为审阅人。目标不能一开始就满足，所有从外部进入 target 的可达边都须满足来源条件和操作限制 |

新增 progress、forbid、serial 见[目标与交错](progress.md)。基础快照记录 format 为 2。多对象投影、并发与中断窗口、严格期限和独立业务记录见[第三版推演](advanced.md)。使用 `--prior` 时生成第三版快照。

scopes 的状态和上下文编号从 0 起，各范围独立。matrix 记录每个合法源、上下文与操作的分支和所有允许结果。reachable 给正向闭包，goals 下的 can_reach 给逆向闭包，incoming 给可达外部入口，no_return 给没有回程的状态。no_allowed_successor 包括预期终态，需按业务区分。

- 每条允许记录的 must_change 列出必变字段。forced_change 仅列出其中新值唯一的字段。free_choices 是仍有分歧的字段。没有后继时查看 frame_example，判断是否漏掉需要联动的字段。
- if_guard_relaxed 给出忽略授权条件后，按已有写集、后置谓词和不变量得到的假想目标。它只解释放松前置的影响，不增加实际允许的边。pending_examples 为每个未决或重叠的操作分支保留一条最短触发前缀。
- 每个目标的 may_pre 和 must_pre 用 [源状态编号, 上下文编号, 操作名] 记录一步可能达到、一步保证达到的组合。两者都要求存在允许后继。存在多个结果时，两组可能不同。若只关心正常入口，再与 reachable 取交集。

移除一条不变量，寻找只违反它的原始状态。移除一条写操作的结果谓词，寻找满足其他约束、却会被原谓词排除的合法目标。拒绝与纯读分支翻转接受判定。缺乏区分力时，查冗余规则、过小取值域或未列入状态的可观察输出。模型变异衡量规范内部区分力，不能证明规则符合真实意图，也没有对项目代码做变异。

退出码 0 表示本次检查没有阻断，只有显式冻结才有锁文件。1 表示存在阻断并已输出诊断。2 表示输入、预算或输出目录错误，不能当作通过。默认预算为 200 万，分别约束状态和分支组合、实际访问的候选后继以及扩展分析的搜索量。超限先切片并保留交界约束。不要截断搜索后宣称得到了完整闭包。
