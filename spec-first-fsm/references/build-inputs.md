# 用构建记录找出受影响的检查

先按[开发交接](implementation.md)确认已有合同、历史通过依据、规定必验项及规则到检查的映射。本流程只读取获准的构建记录、输入输出和既有验证记录。没有合同的项目不能靠一张依赖图证明通过。

## 支持范围

### Vite、Rollup 和通用记录

已有授权构建时把 [recordBundle](../scripts/rollup-record.mjs) 放到最后一个插件位置，传入 `{root,file,builder}`。root 是授权根目录，file 是一个新记录文件的绝对路径，builder 记录工具及版本。只支持单个输出目录。插件在读模块时记源码摘要，在写产物时记录静态、动态引用、入口和模块来源。只用已获准的构建，不运行陌生项目的配置来取得图。来自缓存、外部或虚拟模块，以及未能完整映射的资产会阻止复用。

```powershell
python -I -B -X utf8 scripts/bundle_inputs.py root root/bundle.json --basis "构建版本及图外依赖的核对依据" --out graph.json
python -I -B -X utf8 scripts/focus_checks.py build root/index.json --graph graph.json --evidence root/past.json --out focus
```

其他打包器也可提供同一份 JSON。format 为 1，builder 和 generator 分别标识构建环境和采集器版本，issues 为已知的全局缺口数组。inputs、outputs 均以项目内相对文件名为键，路径用正斜线。每项提供构建当时的 sha256 和 imports 引用列表。输入引用输入，输出引用输出。输出另含 inputs 来源数组，入口产物写 entry 源文件名。归档实际构建记录，不能从今天的文件倒填旧摘要。

只要缺少同版依据、实际字节不符、来源或引用不全，就保留相应缺口。共享配置、环境及工具链的图外影响必须单独覆盖。检查项的历史依据还需人工核实来源及授权。摘要相符不证明执行过检查。必验项保留。同条件的通过证据无需重跑。工具仅建议复核范围。

### esbuild

直接使用 esbuild 导出的 metafile，要求 inputs、outputs、entryPoint、imports 及实际文件可用。图的根目录与 index.json 所在目录、构建记录中的项目根相同。使用相对路径。模块、产物、共享块、样式和每个打包源按依赖关系闭包展开，循环依赖不会无限递归。

元数据不带每份源码的内容摘要。只能在确认源码和产物与记录同版时采集。先在原构建归档中核实这一点，并明确未纳入图的配置、锁文件、编译器版本、插件、生成输入、环境、动态路径和外部服务。环境标识、共享配置和检查定义仍须独立登记。已有记录不能证明时省略 --basis，保持缺口。不要仅凭文件大小判断。未解析的外部模块、虚拟路径、目录外输入、缺失或变化的文件阻止对应入口的复用。

```powershell
python -I -B -X utf8 scripts/build_inputs.py evidence evidence/meta.json --builder "工具版本与构建参数" --basis "同版证据及隐式依赖核对位置" --out evidence/graph.json
python -I -B -X utf8 scripts/focus_checks.py build evidence/index.json --graph evidence/graph.json --evidence evidence/past.json --out audit
```

首次没有历史通过记录就省略 --evidence。用现成同条件快照时跳过第一步。检查的 files 仍需包含该项检查定义或其他手动核清的输入。在每个检查内另加 `"entries":["src/editor.ts"]`，逐项写入真实的输入入口。跨步骤检查列全部相关入口，共同写入或不确定能否独立时保持 flow。外部项目已有的必验要求优先。

## 判读

- 先看 selection.md 的“需要核实”，再看 selection.json 中对应项的 dependencies.files 与 missing。未关联业务行、没有入口、没有可信快照、文件已变、未通过和强制项分别保留。退出 3 代表有待核实项，不能整体放行。
- 同版有效记录只比较有关的依赖子图。修改被间接引用的文件会影响引用它的检查。修改无关入口不会仅因整张图不同而失效。旧版无构建图的签名不能直接当作新版构建证据。
- 缺少构建图时，原先未声明 entries 的人工映射仍走第七版流程。若无法证实完整性，把 complete 设为 false。没有适配的构建工具不自动改用模拟图。发现缺口时先找已有证据，不自动重新构建、跳过发布检查或运行测试。
