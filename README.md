# spec-first-fsm

**这里是研究分支。** [主分支](https://github.com/OneFeiFan/spec-first-fsm/tree/main)的技能保持 v12.7。本分支收录了[十八轮对照结果](docs/research/discovery-results.md)和[探索缺失变量的研究提案](docs/research/missing-concepts.md)。想亲自试用，先看[怎样从一句话发现遗漏](docs/research/discovery-use.md)。切换 Git 分支不会改变已安装的技能。

在设计数据库和接口之前，先找出一句需求里会让两个人做出不同决定的地方。这个 Codex 技能把分歧写成可计算的规则，用一个具体场景请业务方裁决。规则确定后，可以继续检查有限状态机、整理开发约束和核对已有实现。

> 仓库按单拣货，复核以后能装车。没拣好不能装车。同一单不能装两次。

**货已经拣好，但还没复核，司机现在能装车吗？** 原话说复核以后能装车，却没说复核是不是必经步骤。两种做法都能解释原来的例子，司机得到的答复却相反。这就是值得在开工前问清楚的事。

## 第一次使用

想试研究版，在仓库根目录的对话里先说“按当前仓库的 spec-first-fsm/SKILL.md 推演”。使用已安装的版本，可以在 Codex 里直接说下面这段话，换掉最后一句即可。

> 用 $spec-first-fsm 先只看需求，不读代码。找出两种都说得通、但会改变当事人结果的做法。一次只问我一个关键问题，不确定的先留着。我们给客户每两周排一次保洁，既能单独挪其中一次，也能从某一单起整串改期。

还没安装技能，也可以先试两个版本都有的拣货例子。已有本地仓库就直接进入根目录。以下命令下载研究分支，需 Git 和 Python 3.10 或更高版本。

```powershell
git clone --branch codex/knowledge-exploration https://github.com/OneFeiFan/spec-first-fsm.git
Set-Location spec-first-fsm
```

在仓库根目录运行下面两条命令。如果已经生成过 `work/warehouse`，直接用第二条查看结果，或换一个新目录重新计算。

```powershell
python -I -B -X utf8 spec-first-fsm/scripts/premises.py spec-first-fsm/assets/premises/warehouse.json --out work/warehouse
Get-Content -Encoding UTF8 work/warehouse/scene.md
```

看到“已拣货、尚未复核”时能否装车的问题，就走完了第一轮计算。这个例子用 Python 标准库即可。原话如何变成输入，见[第一次推演](docs/start.md)。

## 按你要做的事往下读

| 你关心的事 | 从这里开始 |
|---|---|
| 新项目什么时候接入，只有一句话怎么开始 | [从需求到第一问](docs/start.md) |
| 谁读中文，Python 在算什么，Z3 能证明什么 | [运行原理与数学方法](docs/engine.md) |
| 哪些能力可以直接用，哪些仍离不开人 | [能力、实测和边界](docs/evidence.md) |
| 查输入格式、求解命令和交接步骤 | [技能操作手册](spec-first-fsm/SKILL.md) |
| 研究版如何处理暂缓、改口和交接 | [从一次推演接着做](docs/research/handoff.md) |
| 安装、比较本机副本、打包和回退 | [维护指南](CONTRIBUTING.md) · [版本记录](CHANGELOG.md) |

**业务决定由人确认。** 助手提出的假设、有限模型的证明和真实软件的运行证据各有适用范围。证明通过也需要核对现实中有没有漏掉的人、动作或条件。

## 许可证

本项目的原创代码、文档和示例采用 [MIT 许可证](LICENSE)。

[Montage 示例数据](spec-first-fsm/assets/scale/montage.json)提取自 [WfCommons 的 WfInstances](https://github.com/wfcommons/WfInstances/blob/main/pegasus/montage/montage-chameleon-2mass-10d-001.json)，沿用 [LGPL 3.0](spec-first-fsm/assets/scale/WfInstances-LICENSE.txt)。仓库保留了任务编号和依赖关系，附有数据来源、原始文件摘要及 [GPL 3.0 全文](docs/licenses/GPL-3.0.txt)。
