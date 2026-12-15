# 按已审阅的接口约定核对 JS 和 TS

先保存需求、观察范围和预期结果，再开始读实现。页面、网络请求、存档或其他有副作用的入口只在已有明确授权和隔离条件时检查。没有执行授权时停在静态证据，不擅自导入模块。

## 先确定要核对什么

项目按[已采纳的开发合同](implementation.md)执行。仅核对现成本地依赖的公开文档时，也可在没有用户决策和项目改稿的独立 discover 审阅目录上使用下列命令。每个可达请求都要有契约原句，提议只能说明观察前提。这里的 B、empty 是要检查能否到达的阶段名。

```powershell
python -I -B -X utf8 scripts/build_contract.py review --kind reference --document readme.md --reach B --reach empty --out prior
```

reference 只固定文档模型和观察范围，approval 为空，不能进入产品交接。模型的真假依赖原句解释，脚本只检查引文、引用、结果和证明。不得把既有项目意见改写成参考文档来绕过确认。

- 先约定动作、输入和能独立看到的状态。[调用方案](../assets/calls/plan.json)代表在新队列中依次加入 A、B，再尝试最多三步调用。整个观察过程不读取预期表。每条序列单独新建对象，限同步、无外部状态、已检查过的本地构造器。观察字段可为公开属性或无副作用的有限迭代结果。
- 由需求方或独立规则产生 expected.json。每条序列一项，含 input 数组、initial 观察字典和 steps。每一步含 action、约定的 return 及完整观察字段。JS 空返回写为 `{"type":"undefined"}`，不能与 null 混用。文档未约定某个动作的返回时，事前省略该动作的 return，记录理由。不能在发现差异后改口径。
- 事前在 pre-code.json 中记录 contract、proof、expected 三个文件的 SHA-256 小写值，依次指 prior/contract.json、prior/proof/model.lock.json 和 expected.json。另存文档版本、来源和先后证据。摘要用于识别版本，不能证明作者身份、签收或时间。

## 获准后读源码和产物

使用本地可信的 typescript.js。按[构建证据](build-inputs.md)把同次生成的 bundle.json、源码和产物放在同一根目录。审核构建脚本与代码，确认无联网、写业务数据、读取环境配置或其他超出许可的动作。必须先检查构造器、模块顶层、观察器、参数及传递依赖。运行器会实际导入文件，没有沙箱。

```powershell
node scripts/js_paths.mjs $typescript paths.json local/index.js local/dist/index.mjs
node scripts/observe_calls.mjs local/dist/index.mjs plan.json actual.json $reviewedSha256
python -I -B -X utf8 scripts/compare_calls.py local plan.json expected.json actual.json paths.json comparison.json --ignore-return clear
python -I -B -X utf8 scripts/link_calls.py prior pre-code.json expected.json actual.json comparison.json encoding.json observed-rows.json
```

$reviewedSha256 为事先核对过的产物摘要，不能接收任意用户来稿并自动信任其摘要。编码按[观察字段与回执](../assets/calls/encoding.json)书写。states 需要用真实观测值唯一认出阶段。returns 按动作和回执编码列实际含义。若多个阶段看起来一样，保留不确定性，不按预期补全后态。项目有交接文件时给最后一条命令加 --tasks 指向 tasks.json。

## 判断证据够不够

1. paths.json 分别列源码和产物里的入口、返回、条件、直接赋值、自增减、调用及可能目标。位置从 1 开始。只支持显式分支、顺序语句和有限表达式。拒绝候选也可能只是正常空返回。动态分派、间接调用、未解析导入、循环、异步、生成器、继承等会留下缺口。退出 3 表示有未解析部分。静态路径可能不可达，属性别名、隐式 getter、副作用和同名绑定不能靠语法断定。
2. comparison.json 从零步开始，比较所有声明的短序列和每步结果。缺步骤、多余行为、异常或状态不符要保留首个差异。other_entries 是未纳入本轮调用的语法入口，逐条区分合法辅助方法和额外权限。部分静态证据可以配合独立运行，但不能称为静态证明。
3. observed-rows.json 把观察落回规则编号、任务、原话和最早看到的路径。漏行、无法区分的拒绝、尚无外部送达证据的效果应保留。具体输入上观察一致不保证更长路径、并发、其他初态或环境也一致。
4. 下次核对先用 focus_checks.py 比较真实构建图、传递依赖、工具、输入、原始运行证据、使用环境和检查范围。隐式依赖不清楚时不要把 complete 填为真。共享输入或可达路径变化时，把受影响的连续调用一起列入补验。

## 按归档筛选需复核的序列

仅用于上面这种已核过来源的同步调用。保留原始 plan.json、expected.json、actual.json、paths.json 和 comparison.json，放在同一个 archive 目录。local 指向原路径的授权构建根目录，保留 bundle.json、所有输入和产物。筛选器会读文件和复算比较，既不调用 Node，也不执行项目或测试。

```powershell
python -I -B -X utf8 scripts/trace_impact.py previous.json current.json receipt.json --archive archive --root local --out changes.json
```

先按旧验收时记录的条件整理 previous.json。current.json 使用同一格式，依据本轮预期、实际加载环境和构建证据逐项填写，不能照抄尚未核实的旧摘要。

- protocol 取调用方案，把 depth 改名为 maxSteps，保留 export、setup、actions、observations 和已有的构造参数 args。动作和准备命令各含 call 与 args。沿用 1 到 16 步、含空序列至多 4096 条的原范围。
- assertions.cases 取独立预期，把每项 input 改名为 sequence，保留 initial 和 steps。逐条从同一初态开始，相同前缀的每一步必须一致。动作序列用字符串数组，零步用 `[]`。每步核对动作、全部观察字段和已约定的返回。assertions.rules 为全局规则对象，无额外规则时用 `{}`。若原先约定不比 clear 的返回，可写 `{"ignored_returns":["clear"],"ignore_basis":"接口文档仅约定清空后的内容"}`，并和旧比较记录核对。实际采集仍须保留该步返回。
- independent 用布尔值。只有核清每条均重置、没有跨条状态也不读本条未用动作时才写 true。相同的初态快照无法排除隐藏状态。如果这些条件、运行环境或构建图外依赖未核清，先保留全量复核。
- environment 按下表记录。除 oracle 外，旧值均须与归档一致。构建图或静态位置文件变化会扩大到所有序列，即使某个入口的字节未变。

| 字段 | 旧验收的依据 |
|---|---|
| runtime | actual.json 的 runtime 数组，含运行程序摘要 |
| entry | 将 actual.json 的绝对入口路径解析到授权构建根目录内，记录相对路径，如 `dist/box.mjs`。用正斜线 |
| artifact | actual.json 的 sha256，须与 entry 指向的实际产物字节相符 |
| build | comparison.json 的 identity.graph，即 bundle.json 的文件 SHA-256 |
| driver | actual.json 的 observer，即 observe_calls.mjs 的文件 SHA-256 |
| collector | comparison.json 的 identity.static，即 paths.json 的文件 SHA-256 |
| comparator | comparison.json 的 identity.comparer，即 compare_calls.py 的文件 SHA-256 |
| oracle | 产生独立预期的规则或程序的非空版本标识。需另查来源和版本 |

即使两个目录下的入口字节一致，它们也可能加载不同的相对依赖。入口变化时全部复核。任一版缺少 entry 时，清单会标记 missing_entry，全部序列保留为 unverified。旧回执中的 `spec_only.digest(previous)` 只用于辨认缺少入口的历史记录。

receipt.json 的 plan 填 `trace_impact.plan_digest(trace_impact.read(path))`，其中 path 是指向 previous.json 的 Python Path。该函数按读取顺序紧凑序列化 JSON，再对所得字符串调用 `spec_only.digest`。保留对象键顺序，防止把参数键顺序不同的调用当成同一版本。不要提前排序或将负零改成零。筛选器拒绝负零以及会解析为非有限数的值。

result 填旧 comparison.json 的 seal，passed 是允许考虑的旧序列数组，例如 `[[],["peek"],["peek","peek"]]`。筛选器核对旧计划、原始预期、实际步骤和依赖，并用原比较器逐项重算报告。只有原报告整体匹配且结果一致，才会从 passed 中筛选。只提供旧回执时所有序列标为 unverified。已记录入口但归档不全、依据冲突或比较未通过时退出 2，先检查原始材料，不能据此缩小范围。

changes.json 的 archive 标明入口、比较报告、原始证据摘要和排除的返回。reuse 每项含整条路径的指纹和 evidence，row 是 actual.json 中 rows 的零基下标，digest 是该行的 `spec_only.digest`。两版须独立、全局条件一致、本条所用命令和完整预期一致。run 保留待核对的序列及原因，retired 列出已退出范围的旧序列。先查已有证据再决定补验。退出 0 只表示已生成清单，不能说明分支、内部调用、未观察的返回、实际权限或更长路径已经验证。
