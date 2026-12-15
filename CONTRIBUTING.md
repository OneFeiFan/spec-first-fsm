# 维护 spec-first-fsm

**修改仓库里的 `spec-first-fsm/`，提交后再安装到 Codex。** 仓库是维护源，本机安装是独立副本。切换分支、打标签或回退提交都不会自动改变正在使用的技能。先在仓库根目录检查两份内容有没有分叉。

```powershell
python -I -B -X utf8 tools/skill.py status
```

命令对比 HEAD、工作区的技能目录和当前用户的 Codex 安装，逐文件计算 SHA-256。两项都是 0 处差异就不需要安装。返回 1 表示有差异，2 表示命令未完成。未安装时会显示缺少文件。它忽略 Python 字节码缓存，不检查文档改动，查看全库改动仍用 `git status`。

## 去哪里改

| 要改的东西 | 位置 |
|---|---|
| 助手何时使用技能、先读什么 | [SKILL.md](spec-first-fsm/SKILL.md)、[入口配置](spec-first-fsm/agents/openai.yaml) |
| 业务推演步骤与输入定义 | [references](spec-first-fsm/references/) |
| 算法、命令行与工程检查 | [scripts](spec-first-fsm/scripts/) |
| 可随技能分发的合成例子 | [assets](spec-first-fsm/assets/) |
| 面向使用者的说明与现有证据摘录 | [docs](docs/) |
| 比较、打包、安装 | [tools/skill.py](tools/skill.py) |
| 检查说明与历史摘录 | [tools/check_docs.py](tools/check_docs.py) |

运行时入口与相对链接都在 `spec-first-fsm/` 内。手册里的 `scripts/...` 命令以这个子目录为起点，本页命令从仓库根执行。临时试算放在 `work/`，压缩包放在 `dist/`。别把真实业务代码、聊天、密钥、虚拟环境或用户目录复制进技能。

本项目的原创内容采用 [MIT 许可证](LICENSE)。引入第三方示例时，请写明来源、做过的修改和适用许可。现有的 Montage 数据见[首页的许可说明](README.md#许可证)。

## 环境按任务准备

- 管理工具需要 Git 和 Python 3.10 或更高版本。显式枚举及拣货示例使用标准库。
- 完整证明和符号查询需要 Z3。Windows 可使用本机独立环境 `~/.codex/tools/spec-first-fsm/z3-5.5.0.0`。安装方法和适用平台见[求解器说明](spec-first-fsm/references/solvers.md)。[依赖文件](spec-first-fsm/scripts/z3-win64.txt)固定的是 Windows x64 安装包及其摘要，不能通用于所有平台。
- JS/TS 源码和产物核对按[运行记录指引](spec-first-fsm/references/flow.md)准备 Node.js、TypeScript 编译器及目标工程自己的构建依赖。普通业务推演不需要启动应用。

## 一次改动怎么交付

本地研究分支的[接续说明](docs/research/handoff.md)记录了算法和证据的对应关系。只读教学档案用 `python -I -B -X utf8 tools/study_records.py`，查看隔离试用的两份评分用 `python -I -B -X utf8 tools/trial_archive.py`。这些命令不调用 Z3，不访问业务工程。原始演练记录有当时的模型和脚本摘要，不要用当前版重新生成后覆盖旧分数和耗时。

研究检查按变更选用 `tools/test_*.py` 中相关的案例。带 Z3 的检查用已配置求解器的 Python 运行，例如 `python -I -B -X utf8 tools/test_delivery_scope.py`。环境不含 Z3 时部分方法会跳过，不能算作通过。无关变更沿用同一条件下的已有记录。演练文档内嵌的数据来自 `tools/demo_tree.py`。只有在例子或选题逻辑改变时才导出到新位置，核对语义和按键后一起更新网页与对应的档案检查。

### 提交前后

1. 用 `git status --short` 看现有改动。若安装目录里有直接修改的内容，先对照 `status` 列出的文件，把要保留的部分带回仓库。
2. 先保留一个能暴露问题的场景。改脚本时，核对受影响的输入、允许和拒绝结果。改文档时，核对链接、版本和示例输出即可。相同版本、环境和条件下沿用已有证据。换了业务前提或写入方式，不能沿用原结论。
3. 用 `git diff` 和 `git diff --cached` 审阅准备提交的改动。分开记录行为变化和说明变化。避免在原有模型、输出或审批记录上覆盖重算。
4. 提交后用 `tools/skill.py status` 检查工作区。发布技能时先更新[版本记录](CHANGELOG.md)，再给已确认的提交打带注释的版本标签。只改仓库介绍不需要重发技能。

Git 按原始字节保留技能子目录。旧快照中存在不同换行风格。不要为统一格式批量重写，否则模型和证据的摘要也会改变。

改过说明后执行 `python -I -B -X utf8 tools/check_docs.py`。它只检查本地行内链接的路径、拣货示例和留存结果的关联、历史得分合计以及切片记录格式。它不联网、不重算模型，也无法评价一段解释是否准确。

## 安装与回退

要试研究版，先在本地仓库指定读取 [spec-first-fsm/SKILL.md](spec-first-fsm/SKILL.md)，或导出当前分支的便携包。仓库外已经安装的技能仍是独立副本。以下 v12.7 命令用来演示公开标签的切换，不会自动带上研究版更新。

安装只取指定 Git 提交的技能目录。缺省为 HEAD，未提交的内容不会进入安装。下面以 v12.7 为例，第一条只预览。

```powershell
python -I -B -X utf8 tools/skill.py install --ref v12.7
```

如果确实要切换，先确认预览中“多出”的文件是否还需保留。以下命令会把当前技能目录整体备份到 `~/.codex/skill-backups/spec-first-fsm/install-*/previous`，再把已校验的新目录换到 `~/.codex/skills/spec-first-fsm`。首次安装没有旧目录，内容相同则不写入。

```powershell
python -I -B -X utf8 tools/skill.py install --ref v12.7 --apply
python -I -B -X utf8 tools/skill.py status --ref v12.7
```

回退时换成已有的旧标签，例如 `v11`。不用重置工作区。回退后如果仓库仍在新版本，工作区相对旧标签有差异是正常的，重点看“Codex 安装目录”这一行。旧标签早于维护工具，留在当前分支运行命令即可。工具不会改写既有聊天、项目、业务批准记录或求解器环境。

安装目录本身是 Git 检出或含链接时，工具会停止并提示具体位置。若切换期间文件正被占用，关闭相关占用后检查安装目录与打印出的备份位置。切换失败时，在目标位置为空的情况下工具会尝试恢复原目录。

## 生成便携包

```powershell
python -I -B -X utf8 tools/skill.py pack --ref v12.7 --out dist/spec-first-fsm-v12.7.zip
```

命令按 Git 快照导出，输出压缩包的 SHA-256，拒绝覆盖同名文件。解压后只有一个 `spec-first-fsm/` 文件夹。Git 生成的 ZIP 与最初备份的 ZIP 可以有不同的时间戳和压缩方式，核对技能内容应比较内部文件。

## 备份整个仓库

想保留说明、提交历史和标签，可用 `git bundle create ../spec-first-fsm-backup.bundle --all` 在仓库外生成一个新备份。每次选不同文件名。备份只收录已经提交的内容，不含忽略的输出包和本机安装。

从备份所在的目录执行 `git clone spec-first-fsm-backup.bundle restored-spec-first-fsm`，将文件名换成实际备份名。克隆后可以用 `git tag --list` 查看可恢复的版本。备份只反映创建当天的仓库内容，日后提交不会自动写入旧备份。

[返回首页](README.md) · [从版本差异看修改原因](CHANGELOG.md)
