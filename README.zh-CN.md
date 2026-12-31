# intent-memory

[![Indexed on TensorBlock MCP Index](https://mcp-index.tensorblock.co/v1/servers/github-leongaooo-intent-memory-61577ed2/badge.svg)](https://www.tensorblock.co/mcp/servers/github-leongaooo-intent-memory-61577ed2)

[![ci](https://github.com/leongaooo/intent-memory/actions/workflows/ci.yml/badge.svg)](https://github.com/leongaooo/intent-memory/actions/workflows/ci.yml) [![GitHub Marketplace](https://img.shields.io/badge/marketplace-judgment%20gate-8957e5)](https://github.com/marketplace/actions/intent-memory-judgment-gate) [![PyPI](https://img.shields.io/pypi/v/intent-memory.svg)](https://pypi.org/project/intent-memory/) [![PyPI downloads](https://img.shields.io/pypi/dm/intent-memory.svg)](https://pypi.org/project/intent-memory/) [![intent-memory MCP server](https://glama.ai/mcp/servers/leongaooo/intent-memory/badges/score.svg)](https://glama.ai/mcp/servers/leongaooo/intent-memory) [![Intent Memory on mcp.tc](https://mcp.tc/i/intent-memory/badge.svg)](https://mcp.tc/i/intent-memory) [![Python](https://img.shields.io/pypi/pyversions/intent-memory.svg)](https://pypi.org/project/intent-memory/)

**它记得你的代码，却不记得你当初为什么这么定。**

intent-memory 把规则、理由、例外和本人原话存进本地库，动手之前先查一遍——查不到就什么都不返回，而不是给一个自信的错误答案。只用标准库，不联网，约 4,200 行 Python。[English](README.md)

同一个库也能让 PR 变红。下面是它自己仓库里的一次真实运行（[actions/runs/51740775137](https://github.com/leongaooo/intent-memory-gate-demo/actions/runs/51740775137)）：一个 job 撞上已记录的判断、红了；另一个没有可撞的、通过。不用安装、不用服务、不用 token。

<img src="https://leongaooo.github.io/intent-memory/gate-red-run.png" alt="GitHub Actions 运行摘要：collision summary 显示 intent-memory review_existing，相似度 0.333，撞上「订单列表默认每页 50 条」；fresh summary 显示 record_new_evidence" width="696">

`pipx run --spec intent-memory intent demo`：四条命令，只读。上面那段录了 12 秒。

**手上正有一句话要改？** `pipx run --spec intent-memory intent gate --demo --text "订单列表每页 20 条"` 一行告诉你它会不会让你的 PR 变红、撞上哪条已经定过的事——和 CI 走同一条路，只读，不用先建库。

<img src="https://leongaooo.github.io/intent-memory/gate-local-run.png" alt="intent gate 的终端输出：review_existing，撞上 订单列表默认每页 50 条，相似度 0.455" width="700">

![终端里的四条命令：新库拒绝写入，本人用自己的话授权，写进 8 秒上限和离线例外，最后一次提问带回了那条例外](https://leongaooo.github.io/intent-memory/demo-after-install.gif)

在线下单最多等 8 秒。夜间对账要跑两分钟，也得停吗？

| AI 记得什么 | 示例结果 |
| --- | --- |
| 无记忆 | 找不到当初的约定，再来问你。 |
| 只记规则 | 第 8 秒就停了，还有流水没核完。 |
| 完整判断 | 查到离线任务例外，对账继续。本次用时两分钟。 |

![官网首屏：深空星图背景，三档开关分别对应无记忆、只记规则、完整判断](https://leongaooo.github.io/intent-memory/hero-zh.png)

**[运行只读示例](https://leongaooo.github.io/intent-memory/)** · **[接入我的项目](https://leongaooo.github.io/intent-memory/#install)** · [中文体验 · 选个岗位](https://leongaooo.github.io/intent-memory/playground.html) · [English · 六道测试题](https://leongaooo.github.io/intent-memory/en/playground.html)

已安装 Python 3.10+ 和 pipx 时，也可以在终端运行内置示例。它不会连接客户端或写入你的判断库。

```bash
pipx run --spec intent-memory intent demo
```

按客户端选择接入指南（英文），建议先在临时目录验证。[Codex](examples/codex/) · [Claude Code](examples/claude-code/) · [Cursor](examples/cursor/)

首次在终端运行会多打一行仓库地址，`INTENT_NO_TIPS=1` 可关掉。

CLI 和 MCP 共用同一个 `INTENT_HOME`（默认 `~/.intent-memory`）。新库默认禁止学习，经 `authorize --source … --quote …` 同意后开启；`authorize --off` 关闭写入并保留历史。

照抄五分钟：[`docs/quickstart-5min.md`](docs/quickstart-5min.md) —— 从空库到 `结论 可用`，命令块和 `learn` 用的模板 JSON 都在同一页，能原样抽出来跑（0.7.35 实测）。

[20 项检查 × 5 个种子](https://leongaooo.github.io/intent-memory/evidence.html)用合成数据，演示分钟数是估算。[客户端实测](docs/product-iteration.md#client-checks)覆盖 Claude Code、Codex CLI 新会话主动查询；Cursor CLI 已连通并列五个工具，桌面端与模型查询尚未验证。

[三种结局，页面上走一遍](https://leongaooo.github.io/intent-memory/playground.html) · [Glama 收录页](https://glama.ai/mcp/servers/leongaooo/intent-memory)

**想知道为什么，读长文。** [它不缺聪明，缺的是记性](https://leongaooo.github.io/intent-memory/note-memory-of-judgement.html)：分页被改回 20 的那次，和我自己写错的三条后果句。

**不想装，两条命令先看一次真命中。** 不用自己建库：

```bash
git clone --depth 1 https://github.com/leongaooo/intent-memory && cd intent-memory
python3 -X utf8 scripts/intent.py --root examples/demo-store assess --input examples/demo-store/proposal.json
```

返回「接口超时不能超过 8 秒」这一条，`similarity 0.267`，离线批处理例外一并带出。`examples/demo-store/` 三条合成判断，只读。

每条候选都带 `matched_in`：`statement`、`reason`、`condition` 或 `exception`。句子能靠记录下来的例外命中规则，即使本身与规则没有共同词；但仍需一个完整共词，无关任务返回 `candidates: []`。

中文体验页用预算好的 `assess` 结果，英文测试体验按脚本展示；预估返工时间不代表实测收益。

**给你的职业加一套，一个文件。** 现在十一套里有四套是别人提的（测试、法务、AI 产品实习生、数据分析师），提交里带着名字。起骨架、填、跑自检——自检会一件一件跑真实 `assess`，把没命中的点出来：

```bash
python -X utf8 evals/new_preset.py --key nurse --role 护士 --sub 排班
python -X utf8 evals/new_preset.py --check nurse
```

![同一件合同审查，没装 / 装上 / 只写规则三种结局](./docs/three-states-zh.gif)

**它不该用在哪儿：** 大语料语义召回（用 [Mem0](https://github.com/mem0ai/mem0) 或 [Zep](https://github.com/getzep/zep)）、从聊天里自动抽取记忆（本工具拒绝把猜测当权威存下）、任何多租户场景。如果你的问题是“找到那份对的文档”，这就是错的工具——对比图自己的图注里也这么写。

---


## 一条记录长什么样

```json
{
  "kind": "preference",
  "scope": "project",
  "project_id": "demo-product",
  "statement": "审批进度在列表中直接可见，不进入详情页才显示",
  "reason": "用户说明日常处理量大，需要一眼识别待处理项；更深的业务原因未表达，记为 unknown",
  "conditions": ["日常审批列表的批量处理场景"],
  "exclusions": ["不推广到其他项目"],
  "source": {
    "type": "explicit_user",
    "reference": "2026-12-18 会话",
    "quote": "这个列表上要直接看见审批到哪一步了。"
  },
  "supersedes": null,
  "status": "active"
}
```

`reason` 和 `source.quote` 是必填。只有结论没有理由的不是判断，是猜测——这个工具不允许猜测以权威身份入库；理由缺失就写 `unknown`，不编。

## 在新会话查回第一条判断

[共用测试样例与 CLI 步骤](examples/claude-code/README.md#prepare-a-synthetic-decision)提供两条完整路线。源码始终运行 `python -X utf8 scripts/intent.py`，安装包始终运行 `intent`。先在临时目录运行 `init`，再核对客户端的 `--root` 和 CLI 的 `INTENT_HOME`。只读试用到这里即可。

登记项目和写入判断前，先确认保存位置、原话、理由及例外。授权覆盖整个库，使用同一路线的 `authorize --source … --quote …` 开启，`authorize --off` 关闭后保留历史。用 `brief --project checkout --query "夜间对账"` 核对判断 ID 和例外，再用 `show --project checkout --id <判断ID>` 展开理由与原话。

**只记得旧理由，查不到怎么办？** 保留项目 ID，运行 `brief --project checkout`，从有效判断里找相关条目。用 `show` 展开后，沿 `supersedes` 查看前一版的原话和理由。手里已有旧 ID 时，沿 `superseded_by` 查后续版本。若最后一版已撤销，旧版不会自动恢复。[查看查询步骤和限制](examples/claude-code/README.md#trace-a-decision)

少给了东西必须说明原因，不许静默变短：`truncated_by` 取 `"budget"`（预算不够）、`"limit"`（`--limit` 上限）或 `null`（没有省略）；`deferred_count` 是被推迟的条数；`budget_exceeded` 只表示更窄的一种情况——连 global 判断自身都装不下。这两个字段要一起读，单独读任何一个都会把「被截断」误判成「没有」。有候选判断匹配上、但还没确认成要求时，它不会进 `rules`，而是单独出现在 `candidate_hint` 里（条数、最多三条带 scope 的 id、怎么翻开看）；带 `--project` 查询时，global 候选也在其中。

## 三条入口，按这个顺序

1. **CLI 会话钩子**（`intent hook`）——不靠模型当次是否想起，宿主能挂就挂。主路径。
2. **skill**——挂着钩子也留它：钩子只给判断，skill 给怎么用。
3. **MCP**——让工具常驻客户端的工具表，方便但可选。宿主只能 GUI 填表时（比如豆包的自定义连接器）别把它当入口，`intent mcp-config` 先把配置块算好。

先跑通 1 再考虑 3。装这一步卡在人手填两条绝对路径的，都是顺序搞反了。宿主只能在设置界面里填表、又没有配置文件也没有技能目录时，**不是我们把表填对就行的事**，那条路暂不支持。

## 接进你用的 agent（按装机量排）

先装一次：`pip install intent-memory`。然后照你用的那一行做，最后都用同一条命令验收。

| 你在用 | 装法 | 每次生效 |
|---|---|---|
| VS Code / Copilot | `intent install-link --client vscode`，在终端点开打印出的链接，确认即装 | 会话里粘 `.vscode/mcp.json` 的同一入口，或挂 pre-task 提示 |
| Cursor | `intent install-link --client cursor`，点开链接确认即装 | 同上 |
| Claude Code | `intent install-skill`，再把 `intent hook --cwd .` 挂到 `SessionStart` | 钩子，硬保证 |
| Codex | `intent install-skill`（装到 `~/.agents/skills`）；`AGENTS.md` 第一条写 `intent hook --cwd .` | 靠 AGENTS.md，非硬保证 |
| Cline | `intent mcp-config --client generic` 输出贴进 `cline_mcp_settings.json` | 会话开头让它跑 `intent brief` |
| Claude Desktop | `intent mcp-config --client claude` 贴进 `claude_desktop_config.json`，重启 | 同上 |
| 豆包 | 只能读技能目录：把本仓库作为技能加入（或用 `intent install-skill --target` 指到它的技能目录） | 没有钩子位，靠 SKILL.md 四条动作 |

解释器不是系统 Python 时加 `--python <绝对路径>`：客户端的工作目录通常是 `System32` 之类的地方，`python` 这个词在那里不一定存在。

## 装完怎么算通（一条命令）

```bash
intent check
```

```
库   通过    214 条，revision 281
项目  通过    checkout → /path/to/repo
钩子  通过    能输出 10 行判断
技能  通过    ~/.agents/skills/intent-memory，0.7.35（本机 0.7.35）
结论  可用：库、项目、钩子都通了
下一步  让它在 PR 上拦一次：intent check --workflow
```

全通了才会有最后一行。跑 `intent check --workflow` 会在四行之后直接打出整份 `.github/workflows/intent-gate.yml`——带 checkout、权限和 fail-on，存下来就生效；演示仓库里的 `printed` job 就是从这段原样搬过去的，在真 runner 上确实会红。

四行分别回答：库在不在、当前目录属于哪个项目、钩子跑不跑得出判断、技能装了没。前三行有一行失败就是不可用，行内直接给下一步命令；退出码 1。全通了才会有最后一行"下一步"，那一步是把它接到 PR 上——同一个库，换个用法。输出被管道接走时 JSON 里是同一个判断：`usable` 是布尔值、退出码照样 1，而 `ok` 只说库文件本身读得通——库好好的、接线断着，这两个字段会不同。走纯 MCP 的宿主不需要第四行，显示"不适用"是正常的。在终端里不带参数就是这个表；输出被管道接走时加 `--text` 仍出表，否则给 JSON。

这个表目前只在我自己机器上验过。你在你的机器上跑完，把四行贴到 [#40](https://github.com/leongaooo/intent-memory/issues/40)（Windows / macOS / Linux / 宿主钩子 / MCP 客户端 / 文档对照 六个位置），或者直接开 PR 往 [`testing/reports/`](testing/README.md) 加一份报告——合并后署你的名。**失败的最有用。**

## 装成宿主能读的 skill

```bash
pip install intent-memory
intent install-skill          # 装到 ~/.agents/skills/intent-memory（有 .claude/.codex/.cursor 就装那儿）
```

两条命令，不用克隆。技能文档随 wheel 一起发行，`install-skill` 只同步 `SKILL.md`、`references/`、`templates/`，目标里的 `data/` 一个字节都不动；`--check` 有漂移返回 1，`--dry-run` 只列会改哪些文件。

要让 skill 与 MCP 读同一份判断，请给 skill 的 CLI 设置同一 `INTENT_HOME`，并在新会话核对实际工具调用。

## 接到智能体里（MCP）

按 [Codex 指南](examples/codex/)、[Claude Code 指南](examples/claude-code/)或 [Cursor 指南](examples/cursor/)配置服务，核对连接状态，并在新会话分别测试在线下单和夜间对账。

官方注册表里叫 `io.github.leongaooo/intent-memory`，读 `registry.modelcontextprotocol.io` 的客户端不用再贴路径。

三个读取工具：`memory_brief`、`memory_show`、`memory_check`；两个写入工具：`memory_learn` 记的是用户原话、原因，以及让它不外溢的例外，`memory_withdraw` 把用户已经放弃的那条停掉，同样要原话。

`memory_learn` 和 `memory_withdraw` 遵循 CLI 的同一写入授权。客户端列出工具后，仍需检查助手是否调用了工具、传入了正确的项目 ID 并按例外回答。

## 让它每次生效（会话钩子）

技能和 MCP 都回答不了"这次开工到底读了没有"——那取决于模型当次是否想起。要变成硬入口，得挂在宿主上：

```bash
intent hook --cwd .
```

从 clone 或 skill 目录直接跑时用 `python -X utf8 scripts/intent.py hook --cwd .`，两者同一条命令。

这条命令只读：按当前目录匹配已登记的工作区，把项目判断和几条通用判断打成一段纯文本。目录没登记、库不存在、工作区映射有歧义时什么都不输出、退出 0，不会把会话弄挂。凡是支持"会话开始时执行命令、把 stdout 注入上下文"的宿主都能直接挂，例如 Claude Code 的 `SessionStart`：

```json
{"hooks":{"SessionStart":[{"hooks":[{"type":"command","command":"intent hook --cwd ."}]}]}}
```

宿主不支持钩子，就在 `AGENTS.md` 里写一行"开工先跑这条命令"。钩子只贴一段摘要，要理由、原话、例外还是得 `brief` 和 `show`。

## 把旧规矩搬进来

`CLAUDE.md`、`AGENTS.md`、`.cursor/rules` 里多半已经堆着一堆规矩：出事那天写下的结论，理由早就没了。`import` 读这些文件，只留下真正在陈述规矩的行，把没人写下来的部分交还给你。

```bash
intent import scan --from CLAUDE.md --project checkout --out import.json   # 库不动；候选落到 import.json
# 改 JSON：把要收的设成 "accept": true，再补 reason / conditions / exclusions
intent import apply --input import.json --expected-revision 12
```

`scan` 不写任何文件，并标出已经和库内生效判断撞上的候选。`apply` 只要有一条候选缺理由或缺例外就整批拒绝——只有结论的规则正是这个库不收的东西。同一个文件跑两次是幂等的。

**`intent init` 会替你说这句话。** 在有 `AGENTS.md`、`CLAUDE.md`、`.cursorrules` 或 `.cursor/rules` 的目录里跑它，它会直接打出扫描那一条命令——空库本身没法用，你早就写下的东西才是第一份值得读的素材。

别因为"现在理由很明显"就跳过。半年后它不明显了，那条规矩就会被套到从来不成立的地方。

**只有一条、不想碰 JSON？** 一行就够：

```bash
intent learn --statement "订单列表默认每页 50 条" \
  --reason "运营按 50 条核对过导出模板" \
  --when "列表页与导出一次性全量共用同一分页" \
  --except "导出一次性全量" \
  --reference "2026-12-25 的对话" --quote "以后订单列表就按 50 条"
```

`--when` / `--except` 可重复。理由、条件、例外、原话，少哪样它都点名说缺哪个然后停下，不代填——替人补条件等于替人做决定。**空列表不算填了**：无条件规则也要写明适用范围和不适用的场景，否则它会被照着当命令执行。`import apply` 撞上不完整的候选时逐条点名缺哪一项（连「空列表≠没填」也说出来），整批不写、库不动。灌完它把下一条命令直接打给你（带库里的项目 id），照着跑就能看见它红。

## 在 CI 里拦住“悄悄改回去”的 PR

同一个库也能守 PR。一个 step，不用服务，提案撞上你定过的判断就红：

```yaml
- uses: leongaooo/intent-memory@v0
  with:
    root: .intent            # 提交进仓库的库；填 demo 就先用包自带的小库试
    text: 订单列表每页 20 条  # 也可以用 input: 指向提案 JSON
    project: demo-orders     # 库里那条判断所属的项目 id；填 demo 时自动取
```

Step summary 永远有一张表：相似度、scope、命中的判断原文。`fail-on: never` 只报告不红；`next-action`、`candidates` 是输出，后面的 step 可以拿来用。它只读库，不写库。

还没提交过库的仓库不算失败：这种情况 step 报 `no_store` 并成功退出，所以把一个新仓库接进来零成本。想让缺库也红，写 `fail-on: strict`。

`v0` 是个会动的指针，每次发版由发布流程挪过去。守着不能重审的东西，就钉 `@v0.7.35` 或 commit SHA。

最快的演示就是故意撞一次：`root: demo` + `text: 订单列表每页 20 条，和系统默认保持一致`，会撞上 demo 里「每页 50 条」那条而失败——demo 的项目 id 自动从库里取，两个输入就够。细节和它的真实边界：[docs/action.md](docs/action.md)。

**三十秒、不用写文件**：[点这个模板仓库](https://github.com/leongaooo/intent-memory-gate-demo)，你的副本在第一次提交就自己跑六个 job：一个真撞红、一个通过、一个走 `@v0` 指针、一个是“仓库里还没有库”的第一次运行（通过并说清缺什么）、一个把 `check --workflow` 打出来的整份门禁原样存下来、还有一个跑在**别人交的判断**上（PR #13 的数据分析师套）也必须红。[现成一份 run 可以直接读](https://github.com/leongaooo/intent-memory-gate-demo/actions/runs/51780739958)。

## 命令

| 命令 | 回答什么 |
|---|---|
| `brief` | 这次任务已经有哪些适用判断，预算内？ |
| `show` | 当时为什么这么定，谁定的，依据是什么？ |
| `assess` | 这条新输入是重复、变体，还是冲突？ |
| `gate` | 这一句话在 CI 里会不会红、撞上了哪条？（只读，和 action 同一条路径） |
| `learn` | 原子提交一条新判断，带 revision 校验 |
| `import` | 我那些旧 `CLAUDE.md` 里的规矩，哪些能变成判断——还差什么？ |
| `review` | 这个事件到底应用了没有？ |
| `outcome` | 复用的判断在实践里站住了没有？ |
| `assets` | 哪些验证过的模块 / 踩坑 / 流程可以复用？ |

## 和现成记忆层比

| | intent-memory | Mem0 | Zep | Letta | agent-decision-memory |
|---|---|---|---|---|---|
| 存储单元 | 判断 + 理由 + 范围 + 例外 | 事实、偏好 | 时序事实 | 智能体自己编辑的记忆文件 | ADR 记录 |
| 能回答“为什么不选 X” | 能 | 不能 | 部分 | 取决于智能体写了什么 | 能 |
| 显式替代链 | 有 | 无写时替身，靠读时排序 | 有（双时态，新事实给旧事实收尾） | 有（git 历史） | 有 |
| 绑定验收证据 | 有 | 无 | 无 | 无 | 关联测试 |
| 运行时 | 本地文件，标准库 | 服务 / 向量库 | 图数据库 | 自有 runtime | 仓库内 markdown |
| 联网调用 | 无 | 有 | 有 | 有 | 无 |
| 自带 A/B 评测 | 有 | 厂商自测 | 厂商自测 | 无 | 无 |

这是一个比记忆平台窄得多的工具，而且是刻意的。要做百万文档的多租户语义召回，去用 Mem0 或 Zep；如果你反复付的代价是“同一个决定被重新讨论一遍”，那是它们没覆盖的那一层。

2026 年这几家各自往哪走了，下面三条都核过原文：

- **Mem0 的 v3 把冲突解析删了。** 写入只 `ADD`，新旧事实并列存，谁相关交给读时排序（[迁移说明](https://docs.mem0.ai/migration/platform-v2-to-v3)）。
- **Zep / Graphiti 让新事实给旧事实收尾。** 双时态加边失效：模型比对语义相近的旧边，冲突就把旧边的 `invalid_at` 设成新的生效时间（[论文](https://arxiv.org/html/2501.13956)）。
- **Entire 的 Dreaming（2026-12）每晚重算一遍。** 新记忆按 waterfall 盖掉旧记忆，存在 git 里（[介绍](https://entire.com/blog/introducing-dreaming-self-improving-agent-memory-for-any-coding-agent)）。

三条答的都是“哪个更新、哪个更相关”。“这条在什么条件下不成立”还是没人存：Zep 会告诉你旧事实到期了，不会告诉你离线批处理例外。这一层就是本仓库要放的东西。

## 可复现的对比

![intent-memory 可复现维度的对比](assets/comparison.svg)

图左侧每个数字都在本仓库上实测，一条命令即可复现；右侧四列依据各项目公开文档标注，**不是我们对其做的实测**。

**我们比的是覆盖范围，不是排名。** Mem0、Zep、Letta、agent-decision-memory 都是比这个项目更成熟、在相邻问题上做得更好的工程；这张表的作用是划清它不该被用在哪，而不是宣称它赢了。有任何一处写错，开 issue，当天改。

比起在榜单上竞争，我们更想向这些项目学习——它们的一些设计取舍，正是这个工具做得这么窄的原因。

**[三臂测试](BENCHMARK.md)**问的是更窄的一件事：没有记忆、有一份 rules file、有这个工具，三种情况下，让正确动作成为可能的那句话到底在不在眼前？18 条合成案例，其中 6 条是对照。一条命令复现：`python3 -X utf8 evals/memory_bench.py`。rules file 记全了每条例外，召回能追平；它每件事都要摊开 12 条判断，这个工具摊开 1.4 条。单句版在[这里](docs/experiment-exception.html)：一条规则、它的例外、一句只有例外能回答的提案，三种取法各自返回什么。

## 给证据，不给口号

仓库里给的是评测装置，不是一个跑分数字：

- `evals/paired_lab.py`：两个全新执行者，一个空库、一个合成学习库，跑同一批任务；只记录任务匹配差异，**不**声称为业务收益。
- `evals/independent_lab.py`：任务逐轮揭示、答案封存，预留任务由另一个执行者处理。
- `evals/simulation_lab.py`：每个种子 20 项契约检查——多轮学习、纠偏、项目隔离、预算、崩溃恢复、并发写者、判定器错误负对照，外加一个「等长干扰」对照，让「0 → 5」的召回差不可能是提示长度造成的。
- `evals/rules_survey/`：167 个仓库的 228 个 `AGENTS.md` / `CLAUDE.md`，每个钉在 commit 上——7079 条规则里 26.2% 写了适用条件，**只有 3.5% 写了失效边界**；173 条带阈值的规则里只有 8.7% 说了这个数什么时候不成立。故意放宽的词表把上界顶到 5.2%。每个计数都在 [`rows.json`](evals/rules_survey/rows.json) 里，引用的总数和数据对不上构建就红——长文见 [每二十八个规则，只有一个写了它什么时候不成立](https://leongaooo.github.io/intent-memory/note-rules-that-say-unless.html)。

报告自带 `claims` 区块，写清它能支撑什么、不能支撑什么（`improvement_over_cold: existence_only`、`agent_behavior: false`）。先读它再读数字：那是结论的边界，不是免责声明。

自己跑：

```bash
python -X utf8 -m unittest discover -s evals -p "test_*.py" -v
```

单元测试不联网，不调模型。

## 怎么参与：六级台阶

从三分钟到改代码，每级都有入口，不用写代码也能留下东西——台阶表在 [CONTRIBUTING.md](CONTRIBUTING.md#六级台阶从零门槛到改代码)。

1. **贴一条判断**：一句话结论 + 为什么 + 哪不适用，不用装、不用代码：[表单](https://github.com/leongaooo/intent-memory/issues/new?template=judgment.yml)。
2. **在你机器上跑 `intent check`**，把四行贴回来：[#40](https://github.com/leongaooo/intent-memory/issues/40)，报告合并进 [`testing/reports/`](testing/README.md)。
3. **把 [判断门禁](docs/action.md) 装到你自己的仓库**，给我一次红、一次绿。`root: demo` 就能跑，不用先整理库。
4. **写你职业的场景**：3 条判断 + 5 件事。
5. **接一条 [good first issue](https://github.com/leongaooo/intent-memory/labels/good%20first%20issue)**。
6. **改代码 / 接新宿主**。

另有一条表外的路，两分钟：**报一个漏判**——一句话本该被某条判断拦住，门禁却放它过去了。先跑 `intent gate --text "<那句话>" --report .`，它只读地回答会红还是不会红，并把版本号、复现命令、summary 原文按模板填好——文件名也按 CI 认的规矩起（日期-那句话-你的署名），你只补一句「为什么它该红」；不想跑命令就交原话、预期判断、实际 `next-action`，收进来的每条都会变成 benchmark 用例，[表单](https://github.com/leongaooo/intent-memory/issues/new?template=break-the-gate.yml) 或 [`testing/break-cases/`](testing/break-cases/README.md)。第一份是我自己撞的：`移除固定分页，改成无限滚动加载` 在 demo 库上 `candidates=0`，绿。

每周真实数字、修了什么、缺什么，记在 [WEEKLY.md](WEEKLY.md)。目前合进来的外部报告 2 份（Ubuntu 24.04、Windows 11），其中 Ubuntu 那份抓到退出码的 bug，0.7.3 修掉了。

## 想加一套你职业的六件事

体验页十一套预设大部分是我一个人写的，覆盖不了多少行业。给你的职业加一套，改一个文件、跑两条命令，不用碰前端——格式和踩坑说明在 [CONTRIBUTING.md](CONTRIBUTING.md)。不想从零想：[#2](https://github.com/leongaooo/intent-memory/issues/2) 里有一个能直接抄的骨架；目前有四套是外面的人提的：法务套（PR #5）、测试套（PR #8）、AI 产品实习生套（PR #10）、数据分析师套（PR #13），都成了岗位卡。

边界也能这么交：一条规则，配一句「但是」——条件、例外、理由，加本人原话，一个 JSON 文件就够，格式见 [`examples/boundaries/`](examples/boundaries/README.md)。上面那份调查量出来的正是这个形状缺了 96.5% 的时间，每条样本都会变成 `assess` 的测试语料。[#85](https://github.com/leongaooo/intent-memory/issues/95) 收这类样本，不想开 PR 就走 [表单](https://github.com/leongaooo/intent-memory/issues/new?template=boundary.yml)。

## 设计约束

- **写入必须显式授权。** 沉默不算同意；公开克隆默认只读。
- **inbox 只追加。** 原始事件不覆盖，状态由事件派生并带 revision。
- **单写者。** 每次提交都过锁和 revision；崩溃遗留的锁必须由确认无写进程的人手工清理。
- **不静默自我修改。** 不重写自己的规则、宿主的规则或平台记忆。
- **天然可迁移。** 一个目录，`data/` 装下全部；删掉 `data/` 不留痕迹。

## 限制

- 检索是词匹配，不是向量。确定、免费，但字面——换个说法的同义表达会漏。基准 `evals/gate_bench.py`（20 条真规矩 × 35 句提案）上的现状：**该拦的拦下 68%，该放的红了 30%**（那 10 句该绿的是故意挑难的，句句塞了常见词；另有一组 15 句日常无关改动，误红 7%，一句）。红是「请你确认」，不是终审；同一模块、结论互补的两句话会撞上（`给 method 页补索引说明` 撞了版本号规矩），漏的是两边一个词都不共的那类（`把机器加到 8GB` 与「服务器永不升配」）。
- 单用户、文件式。不是多租户，不是服务，不做跨机最终一致。
- 不会自动捕获。智能体必须主动调 `learn`；忘了调，判断就丢了。
- 文档以中文为主，英文文档是翻译中的版本。

**如果它替你省回了一次重复解释**，点个 star，下一个搜「agent 记忆」的人就能找到这里。

## 许可

MIT，见 [LICENSE](LICENSE)。

内部设计与完整操作手册：[docs/handbook.md](docs/handbook.md)。


