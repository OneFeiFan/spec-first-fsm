# 选择求解方式

涉及大型有限状态模型、从初态找最短反例、对照 Z3 与显式搜索时，先明确要找的具体情形。已有相同版本、范围、条件的结果先读记录。工具只处理声明式输入。

| 要解决的问题 | 从哪里开始 |
|---|---|
| 完整域、Z3 策略、终止性和冻结 | [完整证明](proofs.md)与 [prove.py](../scripts/prove.py) |
| 仅用显式矩阵反推、查未定项或延续旧版交接 | [第三版流程](advanced.md)与 [spec_only.py](../scripts/spec_only.py) |
| 从初态查某个禁止状态、越权边、固定并发计划或超时前缀 | [dual.py](../scripts/dual.py) 和一份独立查询 |
| 单向完成的任务依赖图 | 用同一工具和 completion-dag-1 模型，首选显式依赖闭包 |
| 查看已有对照结果或只复查一个案例 | [compare_backends.py](../scripts/compare_backends.py) |

## 本机与移植

相对技能根目录运行。Windows 默认识别用户主目录下 `.codex\tools\spec-first-fsm\z3-5.5.0.0` 独立环境。当前 Python 已有 z3 时使用当前环境。显式算法可独立使用。在其他 Windows x64 机器需要 Z3 时使用以下命令。不要覆盖已有环境。安装包及散列来自 [PyPI](https://pypi.org/project/z3-solver/5.5.0.0/)。

```powershell
$envDir = Join-Path $HOME '.codex\tools\spec-first-fsm\z3-5.5.0.0'
python -I -m venv $envDir
& "$envDir\Scripts\python.exe" -I -m pip --isolated install --only-binary=:all: --require-hashes --no-deps --index-url https://pypi.org/simple -r scripts/z3-win64.txt
```

其他平台使用匹配平台的独立 Python 与 [Z3 Python 包](https://github.com/Z3Prover/z3)，Windows 的散列仅适用于对应 wheel。指定的 z3 或 both 模式缺少依赖会报告错误。不要自动安装到项目环境。

## 同一模型只问一个问题

```powershell
python -I -B -X utf8 scripts/dual.py assets/advanced/joint-slow/model.json assets/scale/joint-slow.query.json --engine both --out work/compare-01
```

用新的输出目录。读 report.md 和 summary.json。原始见证在 explicit.json、z3.json。两端分别从同一模型和查询文件读取输入，记录两个 SHA-256。显式侧按需展开可达状态，符号侧将原始谓词、独占分支、写集以外的保持条件、域与不变量独立翻译为 Z3 公式。它不读取另一端的目标表或见证。两端共用输入校验与具体回放。见证必须逐步复核。多个同长度见证都可以合法，不强求顺序相同。

- `--engine both` 为默认值，分别启动两个子进程。explicit 或 z3 单独指定一方。auto 是启发式选择，依赖图走显式闭包，较大的多操作状态域优先 Z3，其余先显式。状态机一方未决时可换另一方，不能把自动选择算作双端一致。
- 默认 `--ms 15000` 为每端分析阶段的软预算，含构造与搜索，不含启动和证据写出。另有六秒进程余量。`--states 30000` 限显式侧保存的搜索状态，还限制巨大输入字母表和未能约束的初始枚举。`--memory 512` 在 Windows 按子进程工作集采样，单位 MiB。非 Windows 不应用这一内存限制。该限制不是严密峰值保证。
- 返回码 0 为单侧有结论或两侧一致，1 为判定、范围或最短长度有差异，2 为输入、环境或见证失败，3 为超预算或对照不完整。遇到 1 先保留双方证据，回查翻译和抽象，再考虑模型修订。

查询支持以下 JSON。状态机深度为 0 到 256 的整数，包含初态。谓词按[基础格式](model.md)书写。

| 示例 | 找什么 |
|---|---|
| `{"kind":"goal","id":"G1","depth":4}` | 按模型已有的目标类型查询 |
| `{"kind":"state","target":["eq","$phase","expired"],"depth":3}` | 任意可达的指定状态 |
| `{"kind":"step","when":["eq","@role","guest"],"via":["archive"],"target":true,"depth":4}` | 指定上下文、前态与操作能否成功到达指定后继 |

对 goal 的解释必须逐类区分。

- reach 与 avoid 都查能否抵达目标。对 avoid，SAT 给出反例。对 reach，SAT 给出正例。forbid 查是否存在禁止的成功边。
- window 只从同时满足初态与 where 的状态开始，深度必须等于所有计划的总步数。寻找最早违反 always、必须接受却被拒绝，或最后违反 finish 的路径。每条任务保持自身顺序。需要全窗口次数或从任意可达起点复核时，使用原有完整求解器。
- deadline 从同时满足初态与 where 的状态开始，按获准动作的时长上界寻找第一次超过期限的前缀。达到目标就停止计时。停滞、零时循环或试图证明必然终止，须另跑完整进度分析。
- entry、recover、projection、serial、progress 的完整语义没有直接翻译。必要时给出明确的局部 state 或 step 查询，标出检验的只是哪个推论。不要将单个反例搜索升级为整套目标的验证。

**UNSAT 只排除了这次检查的情形。** 其他条件保持不变时，未规定的、重叠的、没有合法后继的分支均不产生可选的成功边。故意不推断未知部分。只看到 UNKNOWN、缺少某方结果或仍有业务疑问时不得写“通过”。此工具从不生成冻结快照。

## 两类加速及其边界

- 计数差。对于形如“累计量大于若干布尔谓词的成立个数”，Z3 分析每条允许边可能造成的差值变化。未写入的观察量相消。只有能证明每条边的变化量为常数才采用这项化简。初态满足且任意边都不会增加差值时，metrics.inductive 记录额外归纳证据。若初始差为零且不会下降，第一次变正必须使用正增量分支。
- 最早步数。只保留必要字段上的单步约束，给出放宽问题下的最短距离。多个目标只有在任何动作最多写入一个目标字段时才能把距离相加。仅在长度等于该下界时排除不推进目标的动作。检查更长路径时撤销该限制。业务中若需要等待、额外身份确认或一次写多个字段，不能擅自套用最短步数。
- 已完成任务图。只有全部前置都必须完成、不会撤销、任务可单次完成、不存在额外资源或时间冲突的无环图才用此模式。每个节点对应一个是否必要的布尔量。终点必需，其他任务在有后继必需时才必需。无环图的逆向递推决定最小任务集。显式算法独立求祖先集合。SAT 时按拓扑先后回放，检查所有前置、目标、缺失任务和冗余任务。这项比较覆盖整个选定依赖问题，无深度截断。

## 复现方式

[案例清单](../assets/scale/cases.json)记录模型、具体查询和复核预期。可按案例名或组选择。已有交接记录时优先用第一条。只在相关输入或算法变更后用第二条的方式新建记录。

```powershell
python -I -B -X utf8 scripts/compare_backends.py --existing "完整交接目录\demo"
python -I -B -X utf8 scripts/compare_backends.py --run work/new --case delayed
```

分组为 v2、v3、montage、jobs、depth、mixed、blind、guard。状态数超限、超时或一方无法完成时，原始结果照常保留。历史对照按 original、tuned、compact 的算法版本顺序使用每侧最新记录。一次运行中的首次时间不替代后续改动所对应的测量。

## 数据与出处

[Montage 数据](../assets/scale/montage.json)根据 [WfCommons 的公开实例](https://github.com/wfcommons/WfInstances/blob/main/pegasus/montage/montage-chameleon-2mass-10d-001.json)提取，只保留节点 ID、父关系、来源和原始摘要。校验过父子边集合一致。见[原仓库许可](../assets/scale/WfInstances-LICENSE.txt)。没有读取任务执行程序。删边仅发生在单独的故障查询中。

[索引任务生成器](../scripts/indexed_job.py)参考 [Kubernetes Indexed Job 的公开语义](https://kubernetes.io/docs/concepts/workloads/controllers/job/#completion-mode)。索引可有多个尝试，同一索引仅第一次成功计入完成量。每批仅一个重试名额、六阶段和最后一项重复计数故障由本次对照设定。它们不代表 Kubernetes 的具体内部实现或已知缺陷。
