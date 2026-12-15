# 把候选规则交给下一个人

“只办理新生咨询。新生不可能已经毕业。有一人办成了。”假设唯一的属性是是否毕业。表里只剩未毕业这一行，最短的代表式恰好是“总能办”。拿这句话去指导开发，毕业者也会被放行。

**交给开发者的比较材料要带上适用范围。** 限定域里允许或拒绝，域外就写明原因。原始材料、建模者写下的前提、已知样例和候选解释仍然分开。

在[业务属性](attributes.md)或[操作历史](induction.md)的结果目录里，读 attributes.json 或 rules.json。找到要对照的 worlds 行，记下 id。两套解释需要比较时分别导出。不要按排列先后、规则长度或出现次数替人做选择。

~~~powershell
python -I -B -X utf8 scripts/scoped_rules.py 学习结果目录 行为编号 --out candidate.json
~~~

程序校对输入、版本和摘要，只导出能用原始规则和记录独立复核的候选。每个属性样例至少有一种相容填法。操作历史模型从初始状态出发，按此候选实际能走的动作重建可达范围，并重放每一条已知历史。表里不再单独发放一个脱离范围的 predicate。原来只存了表达式的材料不能用来跨模块判断。

在脚本里对同一份输入和导出的候选调用 [bind](../scripts/scoped_rules.py)，拿到查询函数。每次查询都要给齐事实。未知字段仍应先做属性探索。

~~~python
from pathlib import Path
from contrast import read
from premises import Budget
from scoped_rules import bind

lookup = bind(read(Path("out/input.json")), read(Path("candidate.json")), Budget())
reply = lookup({"alum": True})  # 上面的单属性例子
~~~

- allow 和 deny 表示在当前候选里允许或拒绝。
- outside 配 excluded 时由 by 列出排除依据编号。scope.excluded 还保留同时被遮住的规则。
- outside 配 hard_guard 时表示能到达，但目标动作已有硬前提未满足。不要拿它当作学到的拒绝例。
- outside 配 unreachable 时，这组事实在当前候选下走不到。换一种规则后要重新计算。

这项核对只针对一条候选，不保证候选找全或原话解释正确。不输出项目合同，也不改变许可。需正式交接时，先在[逐轮审阅](replies.md)里确认两个结果的分歧，再核对[开发范围](implementation.md)。
