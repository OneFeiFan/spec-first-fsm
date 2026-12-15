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

## 把运行记录接到任务

仅限授权、隔离、已检查过的本地构建。用 [rollup-record.mjs](../scripts/rollup-record.mjs) 留下输入及入口。已审核的驱动从 [local_coverage.mjs](../scripts/local_coverage.mjs) 导入 recorder。以产物绝对路径和预先核对的 SHA-256 创建记录器，再导入返回的 url。每个动作前后调用 checkpoint，标签唯一，分开初始化、执行和事后检查，最终调用 finish，把结果放在 observed.json 的 coverage。抓取与业务在同一 Node 进程，不开启端口。

[runtime_link.py](../scripts/runtime_link.py) 核对工具版本与构建字节，按 UTF-16 起止范围把运行记录匹配到产物函数，再按公开名找到源入口。public 中的 checkpoints 只能说明这段时间进入过函数。守卫、拒绝原因、内部调用关系和观察到的业务结果仍须逐项取证。压缩重命名、无法唯一定位的函数和全局初始化另记未解。

每项任务给出原话与规则号、前置状态、动作、允许和拒绝的结果、入口文件与行、可能波及的模块、观察标签、独立比较结果和剩余限制。一次只要有一个关键条件未决，就将对应验收留空，不能因入口曾调用而勾选通过。

## 变更时只补有影响的路径

```powershell
python -I -B -X utf8 scripts/trace_impact.py previous.json current.json receipt.json --out changes.json
```

计划中的 protocol 包含 actions、maxSteps、初态和所有观察条件。assertions 含 rules 与 cases，每个 case 有 sequence、steps 和预期快照，每步有 action。先单独检查深度内所有序列的预期都存在。environment 逐项记录 runtime、artifact、build、driver、collector、comparator、oracle 的版本或字节摘要。independent 仅在每条序列初态独立、没有跨条记忆、不会读取未使用的动作配置时为真。

receipt 中 plan 为旧计划用 spec_only.digest 得到的摘要，result 指向已核对的旧验收摘要，passed 只填其中逐条通过的动作序列。调用方要独立核对验收文件和执行环境，不能仅凭自填记录确认。reuse 里的每条要求原先通过、环境和全局条件一致、涉及的命令及整条预期均一致。run 列出变化原因。retired 表示不再适用。隔离无据、环境变化或上次缺数据时不直接复用。比较器只筛选已有证据，不运行项目，不证明未测的路径。
