# 从采纳记录到开发交接

含多个实时并发动作、外部可改变状态、多实例或带时限的流程，先核对[完整建模范围](proofs.md)。自动编译桥只处理单个生命周期内完全可观测、顺序原子、确定的阶段和事件。覆盖不了的义务写在交接页，另行建模，不把它们当作已验证。

## 1. 编译、证明和差异

只有步骤、先后关系和若干生效观察时，先看[生效条件的交接示例](stage-bridge.md)。转换程序输出待审草案，仍经下述采纳和证明流程。

```powershell
python -B scripts/build_contract.py accepted --kind project --out build-1
python -B scripts/build_contract.py accepted-new --kind project --previous build-1 --out build-2
```

accepted 是已明确采纳的问答目录。演示使用 --kind demo，始终另存，不能进入真实项目。构建工具读取确认记录并调用第六版证明器。任何确认缺失、摘要错误、未决或义务失败都不交付 contract.json。脚本只生成交接文件，不改业务代码。若实际背景有独立需求校验材料，按[公理审查](axioms.md)另作对照，保留独立来源。由同一份材料生成的操作表不是第二份独立证据。

- model.json 将每次请求投影到原阶段、上次成功回执和需要限制为一次的效果计数。计数 2 表示两次或以上。已获准的通知回执可以只改变回执。拒绝必须保持状态。不可达的外部输入按整表采纳时明示的边界拒绝。
- proof/model.lock.json 固定这份有限模型。工具再逐一对照每个可达的操作、判定、后继、回执和计数更新。具体验收仍须核对真实系统的发放、撤销和重试有没有对应上标签。若业务要求整体必停、期限、回滚或公平性，须另行提交所需完整证明，不能从一个 reach 目标推断。
- development.md 交给开发者。contract.json 的 rows 和 paths 提供操作编号、输入阶段、决定、写入、外部效果和到达前缀。先明确实际入口、状态归属、事务边界、重复处理方式和证据位置，再动代码。不要按抽象模型逐字照搬存储结构。
- impact.json 将当前请求逐一分到 direct（直接改变）、downstream（沿旧版或新版路径可能受影响）和 untouched（其余请求）。首次交接全部列入 direct。循环可能让影响回到起点。已移除的请求另列 retired，旧路径和原处理方式保留在 changes。核对这些旧入口是否已停用，并检查遗留调用。范围、环境或义务变化时复核全部请求。
- 按“阶段.事件”定位同一请求。调换阶段或事件的排列也可能让规则号互换。即使处理方式相同，规则号变化的请求也列入 direct。逐项核对 changes 中的 before.rule 和 after.rule，重新映射实现位置和验证证据，避免把旧规则号指向另一项请求。新增请求没有 before，移除请求没有 after。两种情况都需要复核全部当前请求。
- 同一采纳记录、模型字节、程序及环境摘要相符时沿用上次冻结证明，仍核对签章和映射。行为变化则重新证明受影响的有限切片。不能由此推断部署产物或用户设备上的行为已经核实。

## 2. 只补有缺口的实现验证

用 `python -B scripts/handoff.py build-1 accepted owners.json --out tasks` 生成任务书。owners.json 以所有事件编号为键，每项都写清谁发起、落实到哪一处、何时提交和用什么证据核对。例如 `{"edit":{"actor":"作者","module":"src/edit.mjs","commit":"修改正文时一并重置批准","check":"改稿后再次请求发布"}}`。tasks.md 列出正反例和到达步骤。tasks.json 给出来源、决定记录和后续影响。权限与模块是责任约定，实际鉴权逻辑和外部副作用另查。

构建时将 impact.json 的文件 SHA-256 写入 contract.json，再计算合同摘要。previous 保存旧合同、旧证明、请求编号集合、完整请求表及各项复核范围的摘要。交接时除核对文件、本轮锁和采纳记录外，还用 changes 逆推旧表，核实新旧范围。对于 delta，从每个直接变化的可达请求在两版中的目标阶段出发，沿两版允许的转移追到没有新阶段为止。到达阶段的其余请求都属于 downstream，包括在那里被拒绝的请求。换表、缺文件、旧表无法还原或分组不符时停止交接，先找回同次构建的文件。摘要只校验记录是否匹配，采纳来源仍须独立核实。

旧合同未记录 impact_sha256 时忽略旧影响表。已绑定影响表但 previous 缺少旧请求表或复核范围依据时，也不采纳局部分类。两种情况下，任务书仍保留已核对的操作和责任分工，impact_mode 与各项 impact 均为 review_all。把没有绑定影响表的旧合同用作 --previous 时，新表标记 review_scope，不给出 untouched 项。全量复核先查已有证据，只补缺口。即使是 untouched，也不能单凭分组跳过实现验证。

在技能目录执行 `node assets/editor/try.mjs 批准 改稿 发布 批准 发布 发布` 可运行本地教学样本。所有通知都在内存中。先查第三步为何拒绝，再查第六步为何没有重复通知。compare_edges.py 的 reachable_coverage 分开统计从初态能衔接的吻合项和不可达的缺口，原有全域返回值保留。

有 esbuild 的实际构建元数据时，优先按[构建依赖与验证范围](build-inputs.md)追踪间接引用和产物。只在来源、同版性和图外依赖均可核实的范围内使用。

用户要求核对实现时，按[双向核对](compare.md)独立提取观察。旧的通过结果要带原始依据。先检查旧日志和实现版本，再决定是否有必要复验。不要用新映射替一份来历不清的旧记录补造指纹。

```powershell
python -B scripts/focus_checks.py build-2 evidence/index.json --evidence evidence/past.json --out check-scope
```

index.json 列出复核环境、共享依赖、每项验证覆盖的阶段.事件与实现依赖。只提供已获授权的本地材料。所有文件相对 index.json 的父目录，工具只计算指纹。把测试本身、配置、加载产物和影响执行的依赖一同列入。完整性没有依据时写 false，漏列的依赖不会被自动发现。

```json
{
  "environment":"实际构建、平台和运行条件标识",
  "shared":["shared-config.json"],
  "checks":{
    "edit":{
      "title":"改稿是否需要重新批准",
      "rows":["fresh.edit"],
      "files":["edit-module.txt","check-definition.txt"],
      "scope":"isolated",
      "basis":"独立入口。列出已核清的上下游和共享配置。",
      "complete":true,
      "mandatory":false
    }
  }
}
```

- isolated 只用于确有证据证明可单独判断的操作。调用链、跨步骤状态、共同写入或难以隔离的情形改用 flow，并列全实现依赖。flow 对比整份操作表。项目已有必验项标 mandatory 为 true。
- 首次不加 --evidence，selection.json 会给出每项当前条件的 fingerprint 和 parts。确认通过并保存真实日志后，在 past.json 中按编号保存对应对象。verdict 为 pass，fingerprint 和 parts 必须来自那次已经验证的条件，artifact 为日志相对路径，sha256 为原始证据文件摘要。工具不执行测试，不解析日志是否可信，助手须查明证据来源。没有对应的既有记录就保持缺口。
- 退出 3 表示有未映射请求或待核实项。先按原因找已有证据，若足够就停止。只有缺少影响结论的证据时才做相应的小范围验证。退出 0 限于所列检查均有匹配的通过记录。既有项目的强制验收、压力测试约定和人工授权仍然有效。不要自动删除测试或跳过流水线。
