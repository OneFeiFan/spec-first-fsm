# 连续的中文自由答复如何处理

## 逐字提取与成稿复核

有 review.json 后，先从当前仍生效的原话生成引用清单。不要从长摘要里复制“已知事实”。交付的事实列从 facts.json 取，业务解释在另一列或另一个段落。引用时要连同否定、例外、时间范围和前提一起看。

```powershell
python -I -B -X utf8 scripts/source_facts.py current/review.json --out source
python -I -B -X utf8 scripts/source_facts.py current/review.json --check delivery/facts.json --out inspected
```

第二条命令适用于交接或生成带事实列的说明。让 delivery/facts.json 真正作为成稿的事实数据源。其格式与 source/facts.json 相同，每条有 id、turn 和 quote。检查遗漏、擅改、来源错置和被撤回的语句。输出里的 notes_to_check 是待复核的转述，即使读起来很合理也没有自动获准。只出一个问题时无需把整份索引发给用户。

摘录“未缴费不可以进场”中的“可以进场”会反转原意。只摘半句、有问号、位置不唯一、需要补充依据、与失效意见重叠或只答了一个选项时，先看 evidence.json 的 context_to_check 和 quotes.md 的上下文。脚本保守地按中文句末标点、问号和叹号取上下文。逗号分开的多条意见也可能被留在这里。保留逐条意见和关联问题，不要为通过检查合并不同决定。选项数字要连同当时的问题读。若原话完整而含义仍有歧义，再决定是否询问。

核对通过只说明可单列的引用全部一致。即使这一栏为空，仍须审阅暂缓、撤回、原问题和上下文。跨句条件、讽刺和代词指代无法靠句末标点解决。交接前把引用放回整段原话，看每个派生句在**所有仍可行的解释**下是否都成立。存在两个相反结果时写明未定。对多种后果用[联合推演](reconcile.md)。不要把未经检查的后半句加回事实列。

有原问题和用户自然回答时，由助手负责语义拆解。脚本整理原话、标记时间和改口线索，检查引用、版本与部分重复。不要把用户没答过的选项、不确定的猜测或外人的话写成承诺。

用户曾明确暂缓，后来单独说“我撤回暂缓的要求。”时，用 `withdraw` 引用这整句并在 `replaces` 指向同一主题上明确暂缓的编号。程序允许少量明确的独立说法，如“取消暂缓”。提问、猜测、只截取“我撤回”、连同别的条件一起改或试图撤回原有正式决定时，不适用这条简化。恢复讨论后仍没有选定业务规则。使用关系推演时见[已有决定的核对](review-scope.md)。

## 首问怎样选

先让一句话中的名词落到具体对象。用户口中的一单会拆成几份，一份按次数还是日历计，谁的许可对哪一版有效？先确认会改变一大片后续答案的前提。别把取用写成配送，把习惯叫法当成时间单位，或用尚未出现的流程逼用户二选一。

核对原先的安排、剩余额度和到期日能否独立变化。试着只撤销部分、撤回后重新做同一件事、两人拿不同版本同时操作、恢复到过期的版本。提醒要分别核对接收人、起算点、重置条件、收到回复但仍未同意的情形。只保留能说出两种不同后果的真分歧。相同决定影响很多步骤时，合成一个能看懂的场景，先问这一个。

## 留下下一轮可继续用的材料

原材料是一份 JSON。id 标记业务，opening 是原始首句。turns 按轮次存 id、question、reply。首句来源编号固定为 opening。先从原话找有业务后果的分歧。每步只展示最重要的一题，不直接发问题总表。

```powershell
python -I -B -X utf8 scripts/reply_review.py raw.json --through 0 --out opening
python -I -B -X utf8 scripts/reply_review.py raw.json --through 0 --annotate first.json --out first
python -I -B -X utf8 scripts/reply_review.py raw.json --annotate all.json --prev first --out last
```

不写 --through 表示读到最后一条。first.json 和 all.json 的格式如下。questions 可以为空。一个回答里的多个独立决定分开记录，不可将整段改口一并覆盖。接续时 claims 列表在原有条目后追加，questions 是根据目前仍有效的信息重新筛选的问题。

```json
{
 "claims":[
  {"id":"A","turn":"opening","quote":"可以预约","topic":"access","kind":"stated","statement":"允许提出预约"},
  {"id":"B","turn":"01.1","quote":"可能要等一下","topic":"wait","kind":"uncertain","statement":"是否保留资格还未定"}
 ],
 "questions":[
  {"topic":"wait","refs":["A","B"],"change":"假如只剩最后一个位置，申请还没办完，别人也来申请。","question":"要先留给第一位吗？","options":["先留给第一位","先办完的人取得位置"],"impact":"决定申请时是否先占名额"}
 ]
}
```

- quote 必须连续、逐字来自对应回复。问题只能用来解释答复，不能假扮用户的话。跨句支撑用 also 数组追加 turn 和 quote。可据一个短回答结合原问题解释原意。时间点、单位、区间端点、谁能用、例外、撤销范围和后果要分开核实。
- stated 明确陈述，outside 明确排除，uncertain 犹豫或缺依据，reported 转述，proposal 助手补出的待审假说，defer 明确暂缓，context 只记背景或不新增含义的重复。不能用 context 隐藏约束。原话再明确也不自动批准整份规范。
- topic 是稳定的决定编号。明确改口在相同 topic 下加新的 stated，replaces 数组只列被替代的当前声明 id。仅撤销用 withdraw 加 replaces，不推断撤回就同意相反做法。已确认的主规则有局部例外时分清范围，未被撤回的部分保留。仍冲突的两句话用相同 topic 同时保留并确认。转述或未确定表达不能覆盖确定的前提。暂缓的事不立刻再问。
- 主动变换操作人、入口、数量、时间边界、失败和操作先后。对照两种仍有依据的实际后果。仅在影响开发且原文仍无法决定时追问，按损失和依赖排序，别把已知事实反问一遍。回答已有明确口径时不要因提问模板强行制造争议。
- review.json 内含原始输入、有效项、替代关系、出处及未决。next.md 只显示首问。负担记录区分输入里的历史问答、助手提出的问题和实际人类回复。未经现场回答的项目保持空值。

脚本核对主引文和每一条 also。它查看引文本身和该轮原话中每次出现时涉及的分句。同一轮既有“提交即占。”也有“提交即占？”，只引“提交即占”会留下疑问。可以补全引文来区分两处，仍要审阅另一处的含义。逗号、句号、分号、问号、叹号和换行分隔的其他意见单独核对。“新生不可能已毕业”中的“不可能”表示明确否定，截掉“不”或原句写成“并非不可能”时仍需复核。这些提示无法识别所有否定范围、反问和转述。

有未定线索的声明不能用 replaces 撤回或替代原有决定。先记录为 uncertain 或 reported，等用户明确后另加修订。用户明确说“先不定”或“暂缓”时可用 defer 暂停追问，决定仍在 pending.claims 中。暂缓不能撤销已确认的决定，若用户另有明确撤回，单独引用并列出撤回范围。

### 查看一份完整样例

[取书柜演练](../assets/replies/raw.json)把三轮原话作为一批输入，另附[注释](../assets/replies/annotations.json)和[映射](../assets/replies/links.json)。真实逐轮使用时，每轮都传 --prev，不能只截取最后一问。

```powershell
$example = "assets/replies"
python -I -B -X utf8 scripts/reply_review.py "$example/raw.json" --annotate "$example/annotations.json" --out answers
python -I -B -X utf8 scripts/discover.py "$example/brief.json" --replies answers/review.json --bindings "$example/links.json" --out inspect-book
```

先看 inspect-book/review.md。家人原可代取，后来明确改成仅本人可取。交接须能找到原决定、替代者和拒绝家人代取的具体请求。此处停在审阅页。

“只推这一单”这样的正向范围记为 scope，在 inside 逐字保留，不能放到“不覆盖”下面。scope 与 outside 都不直接授权行为。覆盖每个可达请求，显式列出相应原话和被排除的入口。只给一个允许结果不能支撑“只允许”之类的承诺。还要给出拒绝、不同处理或禁止、限次目标。词语提示只能发现一部分情况，尤其要人工检查是否漏列了违规身份。

### 上轮的问题去哪了

接续时，原主题仍有疑问就在 questions 保留。改名或合并时，在 followup 用 to 指向本轮 questions 中保留的目标主题。每个迁出的旧主题都写明去向和理由。得到明确答案或用户要求暂缓时，用 claims 列出依据。以下两种去向的编号按本轮实际记录替换。

```json
{"followup":{"原有期限":{"to":"跨日取时","reason":"日期明确，但整点按哪边时间还不清楚"},"通知次数":{"claims":["C"],"reason":"本轮已明确同一笔只发一回"}}}
```

claims 所列依据都必须仍有效、与旧问题同 topic，且属于明确陈述、排除、范围界定或明确暂缓。至少一条主引文来自上次记录之后新增的回复。重标旧原话、引用疑问、暂缓意图不明或同一主题仍有冲突时，保留问题。例如追问“提交即占名额吗？”，用户只回答“通知用短信”，就记录通知方式，继续保留名额问题。脚本能检查编号和引文，原话是否真正回答了这个问题仍需人工核实。

pending 集中列出未决声明、追问、重合主题、未引用片段和疑似不确定的定论。兼容的补充可用 `"compatible":{"时限":{"refs":["A","B"],"reason":"A 说明时间单位，B 说明从哪一刻开始"}}` 明示理由，须人工核实，并覆盖当前该主题的所有编号。矛盾保留，不可强行解释为互补。原话含多种含义时分段引述，避免把暂缓同已经决定的部分混在一起。误解或改口在新一轮用替代关系改正，不能直接覆盖原声明。无法定案时先按多个候选推演。

只在需要评估问答负担时运行 `reply_cost.py log.json counts.json`。log 填 source 和 turns，每轮列 id、origin、prompt、decisions 与 reply。decisions 填实际需决定的事项数，未收到回答时 reply 为 null。live 为这次真人问答，historical 为以往明确配对的问答，replay 为回放，preview 为尚未发出的预览。脚本只核对相同措辞，是否换个说法重问仍须审阅。

### 跨过了几次原话修订

上次有草案的版本是 A。接着 B 暂缓，C 恢复讨论，D 才给出决定。保留 B、C 两次原话审查，无需为它们生成可交接草案。用 D 的草案和按 D 填好的映射，按时间顺序带上两份中间记录。

~~~powershell
python -I -B -X utf8 scripts/discover.py draft-D.json --revision-of round-A --via-review B/review.json --via-review C/review.json --replies D/review.json --bindings links-D.json --out round-D
~~~

这里 A 是上次推演目录，B、C、D 是原话审查目录。每接续一次都要保留之前的原句、解释和旧问题去向。替代或撤回决定需要新增回复。重新标注过去的原句不能当作新改口。程序逐版重建，漏掉一版、次序不对或前后记录不符时停止。只有 D 仍有效的明确依据可以参与当前映射。中间版本和起点单列在 `reply_bundle.review_chain`，交接时随 `tasks.json` 保留。相邻版本可省略 `--via-review`。保留历次原始目录和证据，摘要不能替代原件。

### 从原话到交接

使用 `python -I -B -X utf8 scripts/reply_binding.py draft.json last/review.json links.json` 生成空白映射。逐条填写 map 中的 source、rows、goals。source 指向需求里含连续原话的 user 或 contract 来源。rows 填可达的“阶段.动作”和确定结果，含拒绝。goals 填对应的证明目标，例如 `["reach.live","once.send"]`。禁止把无直接关系的目标硬挂到所有回答上。只涉及一格的要求可留空目标数组，但整个范围至少需要一个已关联的证明目标。明确排除的内容须在 outside 逐字写出，行为和目标留空。仅作背景的陈述不得授权。

首次进入推演时在 discover.py 的 brief 文件后加 `--replies last/review.json --bindings links.json`。有旧策略意见时一并加 `--carry 旧目录/session.json` 并原样保留未决回复。后续回答选项用 --prev。原话有补充时先追加注释，再以新版本文档、新映射和 --revision-of 指向上一轮，不沿用批准。看 review.md 核实原文与后果，阻塞时先处理原话。明确采纳后按 discovery.md 交接，tasks.json 的 claims 对应原话，任务带有可执行前缀、责任模块和核对项。语义、原话的真实性和采纳权限仍由经手人核实。
