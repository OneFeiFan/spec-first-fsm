# 把一条开发任务接到真实的代码上

把业务要求、独立预期、操作驱动和判定程序分开。先保存原话、可接受的不同后果、观察范围以及摘要。不要从返回结构倒写目标。没有批准的业务选择只能做条件比较。先读[连续调用的适用条件](calls.md)和[构建证据](build-inputs.md)。

## 先画局部调用关系

用已审阅的本地 TypeScript 编译器文件，限定到列出的源文件和产物。脚本只分析文本。源文件不能来自目录之外，散列应与已有构建记录一致。

```powershell
node scripts/source_flow.mjs $compiler $root source.json src/main.ts src/session.ts dist/app.mjs
python -I -B -X utf8 scripts/runtime_link.py $root source.json observed.json links.json
```

source.json 按文件 exports、nodes 及行列追到函数。确认每一步由哪个分支允许、哪个回执表示拒绝。逐个检查以下几项。

- guards 可能包括短路求值，ends 含正常或异常出口。取值为 false 的返回不必然表示拒绝。把“入口可见、使用许可、实际成功”分别比对。
- captures 提醒有外层变量，writes 记录赋值和删除等显式变化。对象内部更新、回调、代理和平台接口可能改变外部状态。出现未解析的调用或路由，不能从缺少写入推断只读。
- calls 里的 symbol 是符号指向，possible 和 argument 只说明可能经过。检查 modules 中的副作用导入和 issues。退出 3 留有静态缺口，缺口不能当成已覆盖。原生 API、运行时装配、别名和动态分派需要独立观察。
- 例如 `function run(cb = fallback) { return cb() }` 允许调用者换入另一个函数。即使先写 `const fn = cb`，也不能把这次调用归给 fallback。参数默认值、解构默认值和可改写的对象属性不能单凭初值确定目标，查 `unresolved-call` 和入口的 `partial`。对于 `const fallback = () => 1` 和 `const fn = fallback`，可以沿符号追到函数定义。
- 函数声明也可能被改写。例如另一个入口做过 `first = second` 后，`first()` 可能调用 second。函数节点的 `reassignments` 记录显式改写位置。分析器按声明区分同名函数，发现改写后将相关调用留作未解析，不猜测先后次序。
- 入口的 `functions` 与 `review` 列出调用时可能到达的函数和待核实处。另看 `initialization.functions` 和 `initialization.review`，它们从模块顶层和静态导入追到初始化时可能调用的函数。比如加载时 `init()` 用未确定的回调写入状态，随后入口只读取状态，仍应标为 `partial`。不能据此说每次读取都会调用 init。

## 把运行记录接到任务

仅限授权、隔离、已检查过的本地构建。用 [rollup-record.mjs](../scripts/rollup-record.mjs) 留下输入及入口。已审核的驱动从 [local_coverage.mjs](../scripts/local_coverage.mjs) 导入 recorder。以产物绝对路径和预先核对的 SHA-256 创建记录器，再导入返回的 url。每个动作前后调用 checkpoint，标签唯一，分开初始化、执行和事后检查，最终调用 finish，把结果放在 observed.json 的 coverage。抓取与业务在同一 Node 进程，不开启端口。

[runtime_link.py](../scripts/runtime_link.py) 先核对工具版本和 `coverage.file`。保留采集器写入的真实绝对路径，确认它在授权根目录内，并按相对路径查找构建入口。即使两个目录的 app.mjs 字节相同，各自导入的 ./item.mjs 也可能不同。路径缺失、越界、找不到对应入口或摘要不符时，保留缺口，不能按摘要改挂另一份产物。移动过的归档需要另外核实采集时的路径，不能手改记录补齐。

重导出时还要核对最终函数所在文件和 `modules` 列出的全部依赖。源码侧逐项查构建记录的 `inputs`，产物侧逐项查 `outputs`。缺项或记错表时停止关联。仅在静态分析里列过这些文件，无法证明它们属于本次构建。

核对构建记录、静态分析与实际文件的摘要后，按 UTF-16 起止范围把运行记录匹配到产物函数，再按公开名找到源入口。public 中的 checkpoints 只能说明这段时间进入过函数。守卫、拒绝原因、内部调用关系和观察到的业务结果仍须逐项取证。压缩重命名、无法唯一定位的函数和全局初始化另记未解。

每项任务给出原话与规则号、前置状态、动作、允许和拒绝的结果、入口文件与行、可能波及的模块、观察标签、独立比较结果和剩余限制。一次只要有一个关键条件未决，就将对应验收留空，不能因入口曾调用而勾选通过。

## 变更时只补有影响的路径

先找出上次核对用的完整归档和授权构建根目录。按[归档筛选步骤](calls.md#按归档筛选需复核的序列)准备调用计划、逐步预期和旧回执。在技能目录运行以下命令，替换为实际路径。

~~~powershell
python -I -B -X utf8 scripts/trace_impact.py previous.json current.json receipt.json --archive archive --root local --out changes.json
~~~

筛选器用旧比较器的证据逐项核对，不运行项目。没有归档时可以同时省略两个目录选项，所有路径保留在待核对清单里。单靠回执上的通过标记无法缩小范围。先确认每条序列的初态独立，再看变化影响哪些命令和观察结果。无法排除跨条记忆时，保留全部路径。
