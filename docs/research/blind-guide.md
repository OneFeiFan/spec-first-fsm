# 怎样做一次独立评测

读[本轮事先约定](discovery-plan.md)后，先把题面、答案、技能快照和评审能访问的材料分开。每次换版本都用新题。评审只看逐项混排表，不能看到题库、两版答卷或版本映射。本地工具生成摘要来核对材料的前后关系，权限隔离和先后次序仍由主持人负责。

## 两组陌生需求

下面以第一组为例。命令从仓库根运行，材料放在被 Git 忽略的工作目录。每个试答会话只读各自的版本和同一份原话。两版都至多保留六项、展示第一问。答卷保留顺序，另行匿名核对第一问是否把假设当决定、同时追问几件事、违反原句或与内部第一项脱节。

~~~powershell
python -I -B -X utf8 tools/blind_discovery.py prepare work/A/source.json work/A/base.json work/A/candidate.json work/A/blind
~~~

- 原话文件为数组，每案有 `id` 和 `text`。两份答卷也是数组，每案有 `id`、`items`、`prompt`、`why` 和 `notes`。候选中用四段话分别给出 `scene`、`decision`、`left`、`right`，写清场景、决定与两种实际后果。
- 两位评审各自只拿到 `blind/blind.json`。同一决定的不同说法归在相同组内，保留每一项自己的分数和理由。开放评分格式见[工具文件开头](../../tools/blind_discovery.py)。两份评分齐备后封存。保留 `key.json` 私用。
- 封存后才把事先写好的三个评分点交给两位评审。每个点列出混排中所有得 1 或 0.5 的编号，包括语义重复的候选。每个版本在这一点只取最好的一个。两阶段、两组保持评审编号对应。

~~~powershell
python -I -B -X utf8 tools/blind_discovery.py seal work/A/blind work/A/open1.json work/A/open2.json
python -I -B -X utf8 tools/blind_discovery.py score work/A/blind work/A/pre1.json work/A/pre2.json --out work/A/result.json
~~~

第二组用不同的目录。首轮最后运行下列命令。程序对两位评分人分别给出结果，`quantitative_pass` 只代表数字门槛。

~~~powershell
python -I -B -X utf8 tools/blind_discovery.py summary work/A/blind work/B/blind --out work/both.json
~~~

## 校准后另加的一步

按[事前记录的修订](discovery-calibration.md)，后续轮次在试答前每案先由独立模拟负责人记录四条已经考虑过的规则。各题用 `id` 和 `known`，其中 `known` 是四个非空短句组成的数组。两位评审须先按原流程完成开放评分，**在 seal 之后、给出预设之前**才能看这份记录。每位评审用自己原先的语义组名标出哪些已被想到。匹配编号从 1 开始，未匹配的组省略。

~~~json
[{"id":"C1","matches":{"接手时间":2}}]
~~~

对每组执行一次封存。每组之后才能执行上文的 score。最终用下列第二条命令汇总同一版本的两组。

~~~powershell
python -I -B -X utf8 tools/blind_novelty.py seal work/C/blind work/C/prior.json work/C/match1.json work/C/match2.json
python -I -B -X utf8 tools/blind_novelty.py summary work/C/blind work/D/blind --out work/round2.json
~~~

## 保留底稿的比较怎么做

第六轮以后用[追加审议的办法](discovery-selection.md)。在 Git 仓库根、一个空的实验目录中准备原版和要比较的版本。以下命令只把两个快照展开到新的本地目录，不切换工作分支。把研究版本替换为要核对的那一轮提交。

~~~powershell
$run = New-Item -ItemType Directory -Path ("work/run-" + [guid]::NewGuid())
git archive --format=zip --output="$run/base.zip" 240fcee spec-first-fsm
git archive --format=zip --output="$run/candidate.zip" 0290abc spec-first-fsm
Expand-Archive -LiteralPath "$run/base.zip" -DestinationPath "$run/base"
Expand-Archive -LiteralPath "$run/candidate.zip" -DestinationPath "$run/candidate"
~~~

1. 给第一位助手原话和原版快照。请它依照技能，从一句话找开工后会改变结果的遗漏，按上文的格式保留原稿。隐藏后续评分和事前清单。
2. 按文末模板表给相应版本准备独立预想和保护意见。第十五轮要先收齐三份预想，再分别让原会话对照底稿，按[多人预想说明](../../spec-first-fsm/references/forecast-panel.md)汇总。保护意见由只看原话和底稿的另一会话提供。把原话、研究快照、底稿和这些审议材料交给最后一位助手。在答卷中保留问题顺序，仍只实际展示第一问。
3. 两份清单经 prepare 混排。对外问题另外随机编号并去掉来源，交给未接触试答的复核者。评分人遵守上文的两次封存顺序，原话进来之前写的技能示例不能充当独立试题。

实际运行的材料访问受试用约定约束，并未将不同会话放在相互无法访问的磁盘上。归档中只保留匿名计数和材料指纹，外部读者能重算计数，不能只凭指纹恢复题面或重判语义。

## 只拿到数字档案时

~~~powershell
python -I -B -X utf8 tools/check_discovery_report.py docs/research/discovery-AB.json
~~~

这个命令检查逐案汇总与两个版本的数字门槛，另行列出首问审阅中记载的违规数量。若研究版有违规，即使数字过线也要先解决问题。它不重复试答，无法判断语义评分和首问审阅是否妥当，也不验证负责人反馈。

## 一条真实需求

这项评测要在给任何例子之前单独记下负责人已经考虑过的事情。试答只拿一句原话。没有办法保留这份记录就放弃首次发现的归因，问题仍然可以用于讨论。

分开保留原话文件 `source.json` 和事前记录 `before.md`。沿用上文展开的两份快照。**试答前**运行下面的命令，主持人在私有工作记录里另留打印出的摘要。只将原话交给试答方。

~~~powershell
$base = "$run/base/spec-first-fsm"
$candidate = "$run/candidate/spec-first-fsm"
python -I -B -X utf8 tools/blind_owner.py register work/U/private work/U/source.json work/U/before.md $base $candidate
~~~

等两版按各自流程交出清单，再把前面用过的目录按相同顺序交给 pool。它会核对原话、事前记录和两份技能内容。版本之间要使用不同的目录。

~~~powershell
python -I -B -X utf8 tools/blind_discovery.py prepare work/U/source.json work/U/base.json work/U/candidate.json work/U/blind
python -I -B -X utf8 tools/blind_owner.py pool work/U/blind work/U/before.md --record work/U/private/owner-before.json $base $candidate
~~~

主持人只看 `owner-pool.json` 和事前记录。把同一个决定合并成一句话，不能把某一版的合理解释补给另一版，不能临时增添更难的问题。按下列格式写一份归并表，`keys` 列出所有对应编号，`prior` 只在已经想过时填事前依据。

~~~json
[{"keys":["编号甲","编号乙"],"question":"两份名单共用一项记录吗？","prior":""}]
~~~

~~~powershell
python -I -B -X utf8 tools/blind_owner.py pack work/U/blind work/U/groups.json
~~~

发题前主持人另存打印出的摘要，把 `work/U/blind/ratings-form.json` 复制为 `work/U/ratings.json`，保留里面的 `receipt`。只把 `ballot.json` 交给业务负责人，按[五档约定](discovery-plan.md)评分。两版共同问题只问一次。把本人的评价填到副本的 `ratings` 中。若对方给 4 或 5，还要核对会改变的设计。没听到明确评价不能自行换算，拒绝或未答也不能写成 1。

~~~powershell
python -I -B -X utf8 tools/blind_owner.py score work/U/blind work/U/ratings.json work/U/before.md
~~~

事前已知的行即使后来评价高也不计新增。同一人同一题看过后就不再当作首次。真实记录、题面和逐字答卷只留在本地。

首轮已结束的盲评没有这两份独立摘要，沿用当时记录，不追补。新流程的结果中 `record` 对应试答前摘要，`receipt` 对应发题前摘要，揭盲时与另存的两份记录核对。把错的问卷副本交给程序，或在发题后改了归并编号和已知标记，都会导致核对失败。摘要不能证明会话确实只读了授权材料，无法证明谁在何时填写，也不能拦住把其他问卷的分数手工抄到本次副本。主持人仍需核对原始答复。

## 事后追踪换掉的题

有封存底稿并且已完成所有盲评时，可另算哪些原项逐字保留、哪些原项被改写或移出，以及这些位置中有多少是模拟负责人已经考虑过的。示例目录换成两个已封存的题组。

~~~powershell
python -I -B -X utf8 tools/review_diagnostic.py work/grades/K work/grades/L
~~~

`unchanged` 比较场景、决定和两项结果，忽略顺序。相同的两项若被同一评审划入不同语义组、分在有用界线两侧或预设命中分不同，分别计入 `different_group`、`different_value` 和 `different_target`。改一个字也算一次移出、一次补入。这些都是位置数，不能代替逐案按意义去重的正式评分。


## 预测真能找出当事人熟悉的题吗

保留每组的 `votes.json`。在开放评分、事前匹配和预设点全部封存后，按每个原项被提到的次数，查看有多少原项在独立模拟负责人的事前记录中。命令须逐组对上对应文件。原始 items 不要带首尾空白，混排时会去掉这些空白，影响摘要核对。

~~~powershell
python -I -B -X utf8 tools/panel_diagnostic.py --pair work/grades/Q work/panel/Q/votes.json --pair work/grades/R work/panel/R/votes.json
~~~

每位评审各有一份统计。各档的 `n` 是原题数，`known` 是被事前记录覆盖的数量，`replaced` 是后置或改写的原题数，`correct` 是这些被换走的原题中被事前记录覆盖的数量。不能把这份事后统计交给同一批的试用会话再挑一遍题。


## 如何复用相同的试用说明

[说明模板](trial-prompts.json)仅含给不同会话的通用任务，不含题面、实际答卷或用户反馈。把 `{study}` 换成自己的实验目录，模板中其他花括号为题组、版本和角色的代号。只替换指定占位符，保留 JSON 样例的花括号。每个模板附有原运行目录下、代号尚未替换时说明文件的 SHA256，便于与各轮数字档案核对。修改路径会改变文件摘要。

| 谁使用 | 模板 | 输入何时可见 |
|---|---|---|
| 模拟负责人 | prior | 试答前仅给原话，记录单独封存 |
| 固定原版、前五轮研究版 | trial | 仅给已展开的对应技能快照和原话 |
| 三份独立预想 | predict、associate | 先各自记录，再发原稿分别对照。不要发 prior 的记录 |
| 另做的交付推演 | handoff、handoff-match | 先写日常演示中未决定的事项，再看原稿 |
| 第六到十一轮审议 | extend、forecast、panel9、walk10、boundary | 第六轮用 extend，第七和第八轮用 forecast，之后每轮依次用一个模板 |
| 第十二轮独立保护和审议 | preserve、protect12 | 保护会话只看原话和原稿。另一个会话拿到保护意见与预想后再审议 |
| 第十三、十四轮首要风险和审议 | primary、start13 | 独立审阅只标首要风险，审议多查首次交付需要的起点。第十四轮按对应快照另做双向核对 |
| 第十五轮独立保护和审议 | display15、start13 | 先判断首要风险和纯显示项。审议方仍用原版底稿、三份封存的独立预想及审阅意见 |
| 第十六、十七轮独立保护和审议 | ground16、start13 | 先判断首要风险、纯显示和额外结构假设，审议按快照检查同一对象上的条件重合及首问依据 |
| 第十八轮预想和审议 | predict18、associate、ground16、start18 | 分工同前，换题要记录在原题两种答复下的新题后果 |
| 两位独立评审 | open、match、pre | 每阶段都等两人写完并封存再继续。首轮只有 open 和 pre |
| 额外的程序结果复核 | witness-review、cross-review、first-review | 检查程序推导和实际问题有无对应，不参与打分 |

各模板只供相应会话使用。把所有模板一起贴给试答方会透露评测方式。成对试答时，两个版本各自的代号是 `{slot}`，本次答卷和已写出的底稿分别用 `{run}` 和 `{draft}`。用 `{group}` 或 `{g}` 标记当前题组，`{groups}` 表示两个题组，`{n}` 和 `{j}` 分别是独立预想和评审的编号。

