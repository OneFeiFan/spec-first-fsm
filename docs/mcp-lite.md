# 如何在 Codex 中试用本地 MCP

让一个主模型调用本地的有限状态机。可以让它试另一套规则、找出最短分歧，再决定需要问什么。先看[门票演练](../spec-first-fsm/references/mcp-lite.md)。这版验证工具能否接续推演，尚未评测真人首次发现率。

## 安装

以下 PowerShell 命令从含本功能的仓库根目录执行。使用 Python 3.11 或更新版本。用已有环境时，先确认其中有[所需依赖](../spec-first-fsm/scripts/mcp-requirements.txt)。也可以按下面的方式单独安装到用户目录。会话材料无需发给其他模型。

```powershell
$envDir = Join-Path $HOME '.codex/tools/spec-first-fsm/mcp'
python -m venv $envDir
$py = Join-Path $envDir 'Scripts/python.exe'
& $py -m pip install -r spec-first-fsm/scripts/mcp-requirements.txt
python -I -B -X utf8 tools/skill.py install --ref HEAD --apply
$server = Join-Path $HOME '.codex/skills/spec-first-fsm/scripts/fsm_mcp.py'
codex mcp add spec-first-fsm -- $py -I -B -X utf8 $server
```

安装脚本只读取已提交的技能文件，切换前会备份原技能。已注册过同名服务时先看 `codex mcp get spec-first-fsm`。在新会话中调用 `$spec-first-fsm`，用一句话描述要做的事。也可让其他兼容 stdio 的客户端用同一解释器和参数启动。

## 核实与回退

```powershell
& $py -I -B -X utf8 tools/test_mcp_lite.py
& $py -I -B -X utf8 tools/test_mcp_lite.py --stdio --installed
```

第一条检查状态图和边界，第二条按本机 Codex 注册的命令完成一次真实的 stdio 调用。只测工作区服务时去掉 `--installed`。测试不调用语言模型。

如需回到公开的稳定版，移除本地服务并从原标签重新安装。若原来使用的是定制版本，请改用相应提交或保留的安装备份。

```powershell
codex mcp remove spec-first-fsm
python -I -B -X utf8 tools/skill.py install --ref v12.7 --apply
```
