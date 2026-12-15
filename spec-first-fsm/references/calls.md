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
