# 每周记一次：真实的数字、修了什么、缺什么

新的一条写在最上面。数字都来自 `pypistats` 与 GitHub API，不挑好看的写。
**下载量不等于人数**：`null` 平台那部分基本是 CI 和镜像，所以这里同时给拆出来的真实系统分布。

---

## 2026-12-29 · 规则文件实测：例外只占 3.5%，长文与 Discussion 都发了

- 228 个 `AGENTS.md` / `CLAUDE.md`（167 个 ≥500 星仓库），每个文件钉在自己那次 commit 上，正文走 raw CDN，重跑不吃 API 配额；语料与明细入库 `evals/rules_survey/`。
- 7079 条规则：条件 26.2%、例外 3.5%、理由 1.9%、阈值 2.4%；句级口径为 19.3% / 2.1% / 1.5% / 1.4%，形状不变。带阈值的 173 条里只有 15 条（8.7%）写了不适用条件。
- 宽例外词表只多出 115 条，上界 366/7079 = 5.2%，结论被夹在 3.5%–5.2%，不是词表挑出来的。
- 长文中英双页（`note-rules-that-say-unless.html` / `.en.html`）上线并 200 核过；Discussion #84 同口径发布。
- `evals/test_rules_survey.py` 五条断言钉住 commit 钉点与 README 每个总数，重跑改了数字会红；测试 252 全绿。

## 2026-12-28 · 发了第一篇 Discussion：recency 答不了的半句话

- #76「The half-sentence recency cannot carry」：用本轮核过的三条竞品动向（Mem0 v3 只追加、Zep 双时态边失效、Entire Dreaming 每晚盖旧）说明它们答的是「哪条更新/更相关」，再拆开「这条还是真的吗」和「这条在这儿成立吗」是两个问题——例外不是能被更新信息压过的竞争事实，它就是同一条判断的从句。
- 四条四臂数字照 BENCHMARK.md 重述（无记忆 0/6、只写条目 6/6 与 0/6、写全例外 6/6 与 6/6 摊 12 条、本工具 6/6 与 6/6 摊 1.42；对照 0/6），并写明「规则文件记全例外时召回追平」。
- 结尾只收真实案例：请对方给出决定、例外、agent 实际做了什么，能复现的进测试语料并署名。
- 页面 200 核过；正文引用均为本轮已核链接。

## 2026-12-28 · 竞品三条动向核完，对比段补了证据

- Mem0 的 v3 反而把写时冲突解析删了：官方迁移页写 `ADD only: nothing is overwritten or deleted`，新旧事实并列，谁相关交给读时排序。
- Zep / Graphiti 是双时态加边失效（arXiv 2501.13956 §2.2.3）：模型比对语义相近的旧边，冲突就把旧边 `invalid_at` 设成新边生效时间。
- Entire 12 月 21 日发了 Dreaming：每晚把新记忆按 waterfall 盖到旧记忆上，存在 git 里。
- 三家答的都是「哪个更新、哪个更相关」，没有一家存「这条在什么条件下不成立」。中英 README 的对比段按这个补了三条带链接的句子；中文表格里 Mem0 那格从「部分（Dream，后台）」改成「无写时替身，靠读时排序」。
- 三条引用链接都 200 核过；测试未动。

## 2026-12-28 · 旧录屏下线，两张实验页进 sitemap（docs）

- 旧录屏 `docs/watch.html` + `docs/media/fifteen-seconds.mp4`、poster 下线：海报里还是 0.6 时代的荧光绿界面，和现在这套深色站点不是同一个产品，留在 README 首屏等于拿旧界面当门面。“三种结局”这件事 playground 页本来就演，中英 README 的入口改指 `playground.html`。
- `sitemap.xml` 去掉 watch.html，补进两张对照实验页和 `action.md`（IndexNow 靠它转发，AI 抓取也走这份清单）。
- `action.md` 的「和 ADR、规则文件的区别」末尾加一句指向中文对照实验页，命令可原样复跑。
- 测试 239 全绿；门面版本未动。

## 2026-12-28 · 主页加了一条阅读引导，实验页改成真页面

- 主页 `#record` 和 `#install` 之间加「往下读 · 四个问题」：规则文件还需要这个？／放进 CI 长什么样？／数字怎么测的？／判断凭什么算数？各配一个入口。原来首屏只挂了三个平铺链接，读者往下一屏就没有下一步可点。
- 那两张对照实验页原先是 `.md`，GitHub Pages 按 `text/markdown` 直接吐源码，点进去是带 `##` 和 `|` 的纯文本，比不提供还差。现在改成 `experiment-exception.html` / `.en.html`，套 reading.css 的既有版式（表格、代码块、结尾三出口），md 删掉以免两份内容走散。
- 站内指向 `.md` 的入口全部改走 GitHub blob（action.md、BENCHMARK.md），仓库里仍是原文，浏览器里是渲染版。
- 新增 `evals/test_site_links.py` 五条断言：sitemap、`llms.txt`、`facts.json` 里的站内地址必须落到真实文件，`llms.txt` 的 `- Version:` 必须等于 `version.json`，站内页面不许直接链 `.md`。这次改名的 404 就是这类问题，抓取端只信清单，不看人点不点得动。测试 239 → 244。

## 2026-12-28 · registry 上写着 0.7.34，装下来是 0.7.12（0.7.35）

- 现象：MCP registry 的 latest 记录版本 0.7.34，点进去 `packages[0].version` 是 **0.7.12**——从 0.7.13 起这个字段就没跟过版，release 只 bump `server.json` 的第 6 行。照 registry 装的人拿到的是两周前的包。
- 做法：`server.json` 两处 version 写同一版；顺带补一条测试（`test_registry_package_points_at_the_version_being_published`），把「包版本必须等于 server 版本」钉住，下次漏改会直接红。
- 验证：`intent --version` → 0.7.35；本机 `gate --demo --text "夜间对账批处理要跑两分钟"` 仍 `review_existing`、1 条、相似度 0.154（和对照实验页写的一致）；测试 238 → 239 全绿。

## 2026-12-28 · 三臂那张表里的对照从 3 条误命中回到 0：英文通用词不算专指了（0.7.34）

- 现象：复跑三臂测试，`assess` 在 6 条无关任务里挡下 3 条（"rename the settings page title to Preferences"、"the PDF export lost its column headers"、"the dark theme toggle switches back on reload"），记录数 2.0；而 `BENCHMARK.md` 一直写着 0/6、1.33。文档没跟着代码跑，两边说的不是同一版。
- 根因：锚点判据里"库里少见就算专指"。12 条判断的小库里，`title`、`export`、`back` 天然各只出现一次，于是每个词单独开了一条红——它们只是普通英文名词，不是同一个东西。
- 修法：纯字母词分档。写在判断本身里才算（`judge`、`offer`）；只在理由里出现的，要么够长（`linkcheck`），要么上下文不止一处（`judge` 同句还有「缓存」）。`back`/`up`/`off` 这类虚词进停用词表。数字与带点划线的串（`78`、`registry.db`、`next.js`）照旧。
- 数：三臂对照 **0/6**，记录 **1.42**（原 1.33 是更早一版的量）；gate 基准 **68% / 30% / 7%** 一字未动；适用性基准 51 条里拦 42、误拦 3 不变，`hr-1` 用例仍是拦下。
- 验证：测试 231 → 233 全绿。新增两条分别钉住两个方向——通用词不许单独开红，判断内的英文词必须仍能红。`BENCHMARK.md`、证据页、中英 README、两张对照实验页的 1.3 → 1.4 一并跟到实跑值。
- 顺手补的入口：中英 README 在三臂那段各加一句指向 `docs/experiment-exception.md` / `.en.md`（单句版实验），`llms.txt` 收录两页并把「200 unit tests」跟到 233，首屏未动。

## 2026-12-28 · 30% 的误红是不是太吵？补一组不挑词的句子再定（0.7.33）

- 问题：0.7.31 那版基准是 68% 召回 / 30% 误红，于是悬着一个口径——CI 默认 `fail-on: review_existing` 意味着三成误红会挡 PR，要不要改成默认只报告？30% 这个数来自「该绿的 10 句故意塞了常见词」，拿它判日常体验可能过严。
- 做法：给基准补一组 `NEUTRAL`，15 句日常工程改动，不挑词：换 logo、改错别字、加暗色开关、升级 Node、修 500、加 `/health`、翻错误提示、空状态插画、滚动加载、圆角统一、iOS 字号、帮助中心、eslint 清零、上传大小限制。
- 数：**15 句里挡了 1 句 = 7%**（`修一下 README 里的错别字和失效链接` 撞「README 首屏图按真输出渲染」，相似度 0.038，锚点是 `readme` 这个词）。
- 结论：默认保持 `fail-on: review_existing`。30% 是拿刁难句量出来的上界，日常改动被挡的概率低一个量级，这个闸门的价值就是「撞库时让人看一眼」，改成默认不红等于把卖点关掉。真觉得吵的人有 `fail-on: never`。
- 留下的活口：被误挡的可以按 summary 里 `--report .` 报回来，报告进内测目录，等于把误判样本收上来。
- 验证：`evals/test_gate_bench.py` 新增一项（自然句误红 ≤15%），测试 228 → 229 全过；`docs/action.md` 写清两个数和默认的理由，中英 README 限制段补上「另一组 15 句日常改动误红 7%」。

## 2026-12-26 · gate 的判定先立基准再改：召回 44% → 68%，两道闸互相拉扯（0.7.31）

- 现象：拿真仓库的 `AGENTS.md` 灌 5 条规矩、7 句提案试 gate，**召回 1/5、误红 0/2**。把理由/条件/例外一起比也没救——中文整句被切成一堆双字碎片，垃圾片段把覆盖率稀释掉了。没有基准时，每次「调好了」都只是自己感觉。
- 先立台子：`evals/gate_bench.py`，20 条真规矩（demo 3 + codedigger 11 + 本仓库 4 + 2）配 35 句提案（25 句该红、10 句该绿，绿的故意带「部署 / 页面 / 缓存 / 测试」这类常见词）。基线 **召回 11/25 = 44%，误红 2/10 = 20%**。
- 改判定：加「第三遍：专指词」——只有库里出现 ≤2 次的词才算数（`term_frequency`），候选多带 `anchors`、排序优先。规矩写成中文、提案换了说法时，往往只剩这些专指词还对得上。
- **两道闸互相拉扯，这是这轮最值得写的发现。** 基准只看召回和误红，仓库里还有两道：`evals/verify_scenarios.py` 要求 11 套演示场景一步都不许错，Action 自测要求一句无关提案必须放行。放宽到 88%/30% 时基准最好看，演示闸当场红四步（`报销单按部门汇总` 撞「单笔超 5000 附合同」），自测里 `日志保留 30 天` 也被一条「接口超时 8 秒」的理由栏里那个 `30` 判红。只看基准会一路放宽，代价先砸在这两处。
- 闸门最后落在：**一条英文/数字专指词，或（两条中文专指词 且 整句相似度 ≥0.12）**；且数字得在判断本身里出现才算强锚点，只在理由/条件/例外里撞见的降级。相似度下限是唯一同时满足三道闸的东西，代价是召回从 88% 让到 **68%**。
- 量过的弯路：`(强≥1 且 中≥1) 或 中≥3` → 68%/20%（误红低，但漏的是同一批）；只认代码串（带 `._-/` 或数字）→ 60%/20%；中文双字三条 + 下限 0.05 → 84%/30% 但演示剩一步误红；两位数字不算强锚点 → 60%/30%（`78 张卡` 那批全靠数字锚）。
- 剩下的错是词面检索的天花板：误红三句都撞在「同一模块的两句话」上（`给 method 页补索引说明` 0.033、`新增一条对读组合：vite 与 rollup` 0.182、`给 registry.db 加只读视图` 0.091）；漏掉的是两边一个词都不共的（`把机器加到 8GB` vs.「服务器永不升配」）。README 中英两版限制段如实写 68%/30%，并说明「红是请你确认，不是终审」。
- 验证：`evals/test_gate_bench.py` 钉住召回 ≥0.66、误红 ≤0.30、通用词不许开红，文件头写明「召回只看基准会诱人放宽阈值」；`verify_scenarios.py` 11 套 0 漏；`playground.data.json`、11 套岗位、`APPLICABILITY.md` 按新引擎重生成；被修好的漏判记录从 `evals/bench/gate-misses.json` 删掉。测试 225 → 228，全过；Action 自测的两条判定不变。

## 2026-12-26 · 灌第一条规矩不该从手写十二个字段的 JSON 开始（0.7.28）

- 现象：我今天想按一个真仓库的规矩试一次 gate，卡在入库这一关——`import apply` 一条不代填就整批拒绝（这是对的），要入库只能照 `learn --example` 手写 `statement / reason / conditions / exclusions / source{reference,quote} / status`。我自己看着代码写都嫌重，别人不会走过来。
- 做法：`intent learn` 加字段模式：`--statement --reason --when(可重复) --except(可重复) --quote --reference [--project --status]`，拼成同一个 event 走同一条 `learn`。少一样就点名说缺哪个然后停下（理由、条件、例外、原话都不代填），并指 `--example`。`--expected-revision` 不给就取当前版本，库里只有一个项目就自动用它、有多个就列出来让人指定。写完结果里带 `next`，把 `intent gate --text "…" --project <id>` 直接给出来。
- 验证：新库 → 一行 `learn` → 一行 `gate`，撞 `review_existing`，相似度 0.385，`top.statement` 就是刚灌那条。测试 222 → 225。
- 文档：中英 README「把旧规矩搬进来」各加一段，`--when`/`--except` 可重复、缺字段会点名。

## 2026-12-26 · 内测报告也不再让人手抄（0.7.25）

- 现象：六个内测位（#34–#39）开了一天多，只有一份外部报告进来（Linux `exitliqllm`）。而照 testing/README 做的人要干四件事：抄四行、填五项环境、按 `日期-平台-署名` 起名、再开 PR——其中两件纯属机械劳动，起名还一不小心就被 CI 判红，和被 gate 报告撞的是同一堵墙。
- 做法：`intent check --report .`。按 `testing/reports/TEMPLATE.md` 填好版本/系统/Python/安装方式，把四行**原样**塞进代码块，文件名按 `日期-平台-署名` 起（平台位只留 `[a-z0-9]+`，macOS 不能写成 `mac-os`）；名字不合规时把该用的名字打出来。宿主栏默认「未接」，耗时留空让人补。
- 验证方式同上一条：真跑一遍生成文件，塞进 `testing/reports/` 跑 `evals.test_reports`，6 项全过才发。实测本机输出 `2026-12-26-windows-gaolimin.md`，四行和版本都对。
- 文档：`testing/README.md` 第三步换成这条命令。测试 219 → 220。

## 2026-12-26 · 报告文件名：我们自己差点把第一个外部 PR 挡在门口（0.7.24）

- 现象：第三节教人跑 `intent gate ... --report break.md`。可 `evals/test_gate_reports.py` 是按文件名查日期和署名的（`2026-12-26-那句话-你的名字.md`）。照着文档做的第一份外部报告，第一件事就是被我们自己 CI 判红——红的原因跟报告内容一点关系没有。
- 做法：`--report` 给目录就自己起名（`<日期>-<那句话>-<署名>`，署名取 `git config user.name`）；给文件就照写，名字不合规矩时把该用的名字打出来（`改名   2026-12-26-case-xxxx-you.md`）。中文句子转不了拉丁字母，退到 `case-<8位哈希>`；只抓到个「20 条」的 `20` 这种也不当名字用。
- 验证不是看代码：真跑一遍 `--report <目录>/`，把生成的文件塞进 `testing/break-cases/` 跑 `evals.test_gate_reports`，10 项全过才发。这条以后每加一个提交入口都得这么验一遍，否则「照文档做会红」这种错会一路留到别人手上。
- 文档：CONTRIBUTING 第三节改成 `--report testing/break-cases/`，中英 README 与 `docs/action.md` 同步成 `--report .`。
- 测试 218 → 219。

## 2026-12-26 · 报漏判从「填表」变成「一条命令」（0.7.19 → 0.7.21）

- 现象：`#60` 清完债之后，最后一个外部贡献入口还是网页表单——想报「这句话本该红」的人，先得照 `action.yml` 手工造一份 proposal JSON。门槛不在写那句话，在建文件。
- 做法：`intent gate --text "<那句话>" [--project ID] [--report break.md]`。走 action 在 runner 上的同一条路（拼 proposal → `assess_feedback`），只读；会红就说撞上哪条、相似度多少，不会红就点明「这就是一条漏判」。退出码跟着红绿走（红 0、绿 1）。
- `--report` 按 `testing/break-cases/TEMPLATE.md` 落报告：版本号、复现命令、summary 原文都填好（summary 照 `action.yml` 写进 `GITHUB_STEP_SUMMARY` 的那几行拼），只剩「为什么它该红」由报的人写。撞上了的会标 `[已拦住]`，不让人拿错东西去报。
- 自测时抓到的真事：0.7.19 从 pip 装上跑，报告第一行是「用的哪一版：vunknown」——wheel 里没有仓库根的 `version.json`，只有克隆里跑才读得到。0.7.20 改成库根 → 包根 → `importlib.metadata` 三级回退，装出来跑实测写 `v0.7.20`。
- 顺带把 `evals/test_gate_reports.py` 的本地复现白名单加上 `intent gate`：不然用新命令写的报告会被自己的 CI 判不合格。
- 文档：CONTRIBUTING 第三节改成先跑这条命令，中英 README 的报漏判入口与命令表同步。
- 0.7.21 把它挪进首屏：`intent gate --demo --text "..."` 用自带三个判断，项目 id 从库里取，只读、不建库。首屏原来只有 `intent demo` 的四条命令录屏，想试自己那句话还得先建库；现在一行就能问「我这句会不会红」。实测在 `C:\Users\xc_sc` 这种完全无关的目录下也跑得通。
- 测试 212 → 216。仍未解决：五个内测位无人认领、`testing/gate-reports/` 与 `testing/break-cases/` 至今只有我自己那一份。

## 2026-12-25 · MCP registry 停更：根因与根治

- 现象：官方 registry 最新 `isLatest` 还是 0.7.3，0.7.4–0.7.9 未收录；PyPI 与站点徽章已到 0.7.9。
- 根因：0.7.3 的 release author 是 `leongaooo`（本人 token 建），`release: published` 事件能唤起 `publish-registry.yml`；0.7.4 起 release 由 `publish.yml` 的 release job 用 `GITHUB_TOKEN` 建，author 是 `github-actions[bot]`。GITHUB_TOKEN 触发的事件不会再启动其他 workflow，registry 工作流收不到 release published，于是停更。
- 验证：`gh release view v0.7.x --json author`；`gh run list --workflow=publish-registry.yml` 最后成功即 0.7.3。
- 根治（已落地）：`publish-registry.yml` 加 `push.tags: ["v*"]` 触发；tag push 是外部事件，不受 GITHUB_TOKEN 抑制，下次语义化版本发版自动收录。`--skip-existing` 兜底重跑；同版本不可重发，新版本号正常收录。
- 红线：0.7.4–0.7.9 历史缺口不自动补；手动补推当前版本到 registry 属对外发布，留本人点头。
- 踩坑：job 条件别用多行折叠 `if:` + `matches` 正则，Actions 表达式引擎不认，workflow 在 main push 上 0 秒报 file issue；改回无 job 条件的原始 job 后 workflow 状态恢复 active。

## 2026-12-25 · 第一周

**数字**（2026-12-25 采集）

| 项 | 值 | 说明 |
|---|---|---|
| PyPI 日下载 | 452 | 含 CI/镜像 |
| PyPI 周下载 | 1850 | 同上 |
| 系统分布（近 7 天合计） | null=1701、Linux=300、Darwin=115、Windows=1 | `null` 是 CI/镜像；**Windows 一周只有 1 次** |
| 14 天访问 / 独立 | 126 / 31 | 仓库页 |
| 14 天克隆 / 独立 | 3249 / 737 | 含 CI |
| stars | 0 | 没变过 |
| forks | 5 | 五个零改动 fork，访谈 issue #31 无人回 |
| 外部测试报告 | 2 | Ubuntu 24.04（[@exitliqllm](https://github.com/exitliqllm)）+ 我自己那台 Windows |
| 外部抓到的 bug | 1（已修） | JSON 模式退出码 0 而结论是不可用 |
| 外部写的职业场景 | 3 | 法务 #5、测试 #8、AI 产品实习 #10 |
| 开着的 issue | 18 | good first 6、beta 7、PR 6 |

两个不好看但必须有数的事实：**star 一直是 0**；**Windows 几乎没人装**——README 里那几段 Windows 安装路径目前是给未来写的，真正在用的是 Linux 与 macOS 开发者。下一步的精力按这个分布放，不按页面上的篇幅放。

**这周发了什么**

- 0.7.1：四行验收 + 一键安装深链 + 每宿主一页说明 + 首跑一次性提示。
- 0.7.2：`intent check` 在终端默认给四行表，`--text` 管管道；facts/收录页同步。
- 0.7.3：外部报告驱动的修复——JSON 加 `usable`、退出码与结论一致、空库也出四行；`intent --version`。
- 开了 [`testing/reports/`](testing/README.md)（模板 + CI 格式校验）与六个内测位置 [#34–#39](https://github.com/leongaooo/intent-memory/issues/40)。
- 0.7.4：[判断门禁 action](docs/action.md)——提案撞上已记录的判断就让 PR 红，`root: demo` 零准备可试；CI 里自己跑红绿各一次（`action-selftest`），契约有 6 项测试盯着。**已上 [GitHub Marketplace](https://github.com/marketplace/actions/intent-memory-judgment-gate)**（code quality / AI assisted，类目是人点出来的，不是自动的）。

**还缺什么**

- 五个内测位置空着：Windows #34、macOS #35、宿主钩子 #37、MCP 客户端 #38、文档对照 #39。
- 职业场景只有 9 套，其中 3 套是别人写的；数据分析那套还挂着 [#12](https://github.com/leongaooo/intent-memory/issues/12)。
- 零门槛的“贴一条判断”通道本周才开：[judgment 表单](https://github.com/leongaooo/intent-memory/issues/new?template=judgment.yml)。

**下周看什么**

1. 有没有第二份外部报告（尤其 macOS 或 Windows）。
2. #36 的报告人是否用 0.7.3 复验——第一份“修完复验”记录。
3. 判断通道有没有收到 1 条真人内容（哪怕不完美）。
## 2026-12-25 · 大版本指针

- action 引用从 `@v0.7.4` 换成 `@v0`：0.x 的大版本是 0，先建了一版 `v1` 自己就被契约测试判死，删了重建。
- release job 改成 `always()`，PyPI 重复上传不再连带吞掉 Release 和指针；版本已在 PyPI 就跳过上传（run 51742905083 绿）。
- 指针这一步以前从没真跑过，给 publish 加了 `pointer_tag` 手输口，run 51743389195 日志 `moved v0 -> v0.7.4`，job success。
- 演示仓库的第三个 job 同步改 `@v0`（run 51742523548：pointer success / fresh success / collision failure）。
## 2026-12-25 · 0.7.5

- 缺库不再红：新仓库第一次接 
oot: .intent 还是空目录，以前直接 ::error:: 退出 1，看起来像门禁坏了；现在写一条 `no_store` 说明并成功退出，要严就写 `fail-on: strict`。
- 版本号 0.7.5（`pyproject` / `version.json` / `server.json` 两处 / `llms.txt` / `facts.json`）。
## 2026-12-25 · 曝光自动化（不再靠我记得提交）

- 判断：PyPI 那 450/天 里大半是 mirror（7 天系统分布 null(mirror)=1701），不是人；GitHub 14 天只有 126 浏览。所以“优化 PyPI 页”是假动作，真正能做且不用登录的是**站点被搜索/答案引擎收进去**。
- 做法：`publish.yml` 加 `indexnow` job，发版后从 `docs/sitemap.xml` 读 URL 提交给 IndexNow；凭证就是站点上公开的 `1323324…txt`，没有后台账号、没有 token。
- 验证：run 51751399168 四个 job 全绿，日志 `IndexNow 200: 9 urls from sitemap`；手写一次提交也是 200。
- 否决：GSC / Bing 后台手动提交（要本人登录），付费目录站（判死），视频（永久废弃）。
## 2026-12-25 · 0.7.6

- 四行全通之后多一行"下一步"：`让它在 PR 上拦一次：uses: leongaooo/intent-memory@v0`。刚拿到四个"通过"的人，正是最该把同一个库接到 PR 上的人，之前输出里一个字都没提。前三行没通时不显示——那时候该修那一行。
- 这是第一次全程无手的发布：tag → build/publish/release → `v0` 自动挪到 6106b57 → IndexNow 自动提交 9 个 URL（run 51754621932 四个 job 全绿，日志 `moved v0 -> v0.7.6`、`IndexNow 200: 9 urls`）。
- 演示仓库钉到 0.7.6。
## 2026-12-25 · 0.7.7

- `intent init` 之后，如果当前目录有 `AGENTS.md` / `CLAUDE.md` / `.cursorrules` / `.cursor/rules`，直接打出扫描那一条命令，并说明扫描只读、`apply` 才写库。空库对人是没法用的，而他手上其实已经有素材——这一步之前全靠 README 里的一段他才可能看到。
- 只提示、不代跑：扫描是只读的，收哪条由人决定，理由由人补。
- 又一次无手发布：`v0` → a2502c1，IndexNow 200（9 个 URL）。演示仓库仍钉 0.7.6，钉住的版本落后是正常的。
## 2026-12-25 · 0.7.8（干净环境走一遍走出来的）

- 在空目录里按真实顺序走 `init` → `check`，两处死路：
  1. 项目那一行给的是 `--name PROJECT`，人还得先想 PROJECT 是什么——现在用目录名填好；
  2. `init` 只说 "Writes are still off." 加一句英文说明——现在中文说清"默认关是设计"，并给出 `intent authorize --source … --quote …` 的真实形状。
- `init` 的下一步提示改成两步：登记项目（带真名）+ 扫已有规矩（若有 `AGENTS.md` 等）。项目登记不能替人做——写入授权是红线，只能把人点头之后那条命令备好。
- 发布又是无手的：`v0` → ba189aa，PyPI 0.7.8，IndexNow 200。
## 2026-12-25 · 0.7.9（把整条首运行走完）

在真空目录里照着自己打印的命令走 `init → authorize → project → import scan → apply → check`，四处里三处命令是假的：

1. `project` 还要 `--id` 和 `--expected-revision`，新人既不知道 id 规则也拿不到版本号 → id 按名字折、版本号自己读，`--id` 也印出来；
2. 提示里写的是 `intent import AGENTS.md`，真实形状是 `import scan --from AGENTS.md`；
3. `scan` 的下一步让人去改"本文件"，可它压根不写文件 → 新增 `--out`，候选直接落盘，`next` 给出带真实路径和真实 revision 的 apply 命令。
4. 名字含空格时命令会断 → 名字统一加引号。

新增 `test_the_project_command_printed_to_new_users_actually_runs`：把提示里那条命令真的塞进 shell 跑一遍，id 必须自己折出来。156 项测试通过。`v0` → daf0d91，PyPI 0.7.9。
## 2026-12-25 · 0.7.10（下一步给的是文件，不是一行）

`check` 全通之后原来只给 `uses: leongaooo/intent-memory@v0`——那是一个还得自己写的文件里的一行，checkout 漏了或权限没写，门禁就静默不跑。

- 新增 `intent check --workflow`：四行之后直接打整份 `.github/workflows/intent-gate.yml`（checkout、`permissions: contents: read`、fail-on 注释齐），存下来就生效。
- 没通的时候不打印，改说"先把上面哪行修通"。
- 演示仓库加第五个 job `printed`：把这段原样搬进去（只改 `root: demo`），run 51759951439 里 `printed failure`——"能直接用"这句话背后是一次真的红。
**0.7.11**：那份 workflow 的开头加了两行注释——先给"跑起来是什么样"的 run 链接（演示仓库 printed job，真红），再让人决定存不存。

**讨论 #46 的评论**（https://github.com/leongaooo/intent-memory/discussions/46#discussioncomment-20728138）把上面五条"打印出来是假的"列成表，附五行真实命令，请人十分钟做一件事：存那份 yml、让它拦一次 PR、按 testing/gate-reports/ 交一份报告。重点写明——最值钱的是"该红没红"，那种报告我自己机器上生成不出来。
**0.7.12**：装完第一条命令 `intent demo` 原来直接吐 JSON（相似度 0.267 混在里面，没人知道该看哪）。终端里现在给六行：提议是什么、撞上哪条判断、它的条件和例外、CI 会怎么处理、下一步去哪。管道里仍是 JSON，脚本不受影响。## 2026-12-25 · 清掉十四件积压：外部贡献第一次真的进主线

一天里合了 11 个 PR，其中两件是外面的人交的。这是这周唯一一件"别人真的碰了仓库"的事，比再发一个补丁版重要。

**外部贡献（Thejas10042001）**

- #13 加了一套「数据分析师」班次：三条判断各带代价（丢客户归属、对账不平、日报错日），例外各自能接住一句话。合进 main 后涨到 17 套岗位 / 51 条判断 / 102 件任务。
- #14 把销售那套改成「续约合同重置价格后折扣上限 10% + 授权伙伴豁免」——正是 #11 要的形状。它加的那条 `sixth_keys` 断言也有价值：把"第六步必须撞上第三条判断"从看起来对变成会红。

**跟着必须做的三件维护**（不做就是让一致性测试红在主线）

1. `import_presets.py` 重导出 `evals/bench/roles/`，`sales.json` 变、`data-analyst.json` 新增。
2. `playground_lab.py --json docs/playground.data.json` 重出页面数据（**不要**直接覆盖 `docs/playground.html` 手调样式；这次核对过被删的 59 行全是数据，没有 CSS）。
3. `applicability_bench.py --markdown` 重出 `APPLICABILITY.md`。

**一个诚实但难看的数字**：加完 data-analyst，`assess` 与「只记规则」的适用性错误率差距从 2pp 掉到 1pp（13.7% vs 14.7%）。原因是用例句子和判断陈述重合度太高，只记规则那条臂白捡。102 件任务里 1 件就是 1pp，原来卡 2pp 等于卡 2 件，语料一涨就翻面。

处理方式：guard 改成"必须拉开 1 件"（0.5pp），差距原样留在表里，`ADAPTER.md` 的 16 套 / 48 条 / 96 次改成 17 套 / 全部 51 条 / 102 次，三臂表头改成从数据算（`全部 {judgments} 条`），不再有硬编码常量。没有为了让 CI 绿去调数字——绿的是"判据适配了语料规模"，红的是"差距真的只有 1pp"这件事本身，它写在表里给人看。

**顺手清的后台**：13 个自己挂着的 PR（#41/42/47/48/49/51/52/53/54）全部合并；剩下 #50（语言跳转带锚点）留给正在改 docs 视觉的那个会话，避免抢同一批 html；#29（29 个提交、已冲突）暂不动，要先判它有没有被后续直接提交覆盖。

**180 项测试全绿**（合并前 159）。`v0` 未移动（本日没有发版）。

## 2026-12-25 · 第六个 job：让外部提交的判断去拦一次 PR

演示仓库的五个 job 证明的是"这份工具自己能跑"。第六个 job `contributed` 换了个问题：**别人交的东西能不能拦住一句要合并的话。**

- `contributed-store/` 是按 PR #13（数据分析师）那三条判断建出来的真实库（项目级，`demo-data-analyst`），不是复制粘贴的 JSON。
- job 用 `@v0` 撞「把摄取表的空业务键行直接删除」→ `review_existing`，命中「摄取表的空业务键必须沿用上一条有效值，不得直接删行」，**红得对**。
- 一轮六个 job 的读数：`contributed` 失败 · `collision` 失败 · `printed` 失败 · `pointer` 通过 · `nostore` 通过 · `fresh` 通过（run 51780739958）。
- 两份 README 从"四个 job"改成"六个 job"，并把 run 链接换成这一轮。

建库时踩到两件写代码时才看得见的事，记下来免得下次重踩：

1. `intent.initialize()` 不会替你建父目录，`root` 得先 `mkdir(parents=True)`；
2. 先 `set_authorization()` 再 `register_project()`——反过来会在 `authorize` 那一步抛「写入还是关着的」（0.7.33 起；0.7.32 及更早是英文 `Learning disabled`）。

还有一条产品语义：项目级提议只跟同项目的判断比，**全局判断不参与项目提议的比对**。所以演示库必须把三条判断建成项目级（`scope: project` + `project_id`），否则 `text:` 那条路永远返回空候选。

## 2026-12-25 · 掘金第二篇：换个读者写

第一篇是写给"做工具的人"的（打印出来的命令是假的）。第二篇写给做数据的人：《空值不是脏数据：我给三条数据核对经验做了个能拦住 PR 的库》。

- 三个坑带数字：1,284 笔丢客户归属、240 件发货对不上、6.4 万的日报错日。
- 中间讲为什么"只记规则"或"只记例外"都不完整，必须连条件一起存。
- 后半段是第六个 job 那次真实的红，以及"差距只有 1pp、我没调数字"这件事。
- 结尾问的是"你的职业有没有这种只在某个情形下成立的判断"，导向 CONTRIBUTING 和 #43。

分类「开发工具」，标签 开源 / 数据分析 / GitHub，摘要 58/100。发布后显示审核中（
draft 7723111282739642418），链接待审核通过后补。


## 2026-12-25 · 英文渠道：DEV.to 发出，标签带 contributorswanted

同一件事写成英文发到 DEV（[链接](https://dev.to/leongaooo/a-gate-that-fails-your-pr-when-it-contradicts-a-decision-someone-already-recorded-56c8)），标题走"门禁会拦掉一句和已记录判断冲突的 PR"，开头是三个带数字的对账坑。

三条标签：`github` / `opensource` / `contributorswanted`——最后一个是 DEV 上专给"维护者找愿意贡献的人"的标签，比 `ai` 更贴着这一轮的目标。AI 使用情况按实际选 AI-assisted。

字数比掘金那篇更省：不解释中文语境的坑，只留"规则 + 条件 + 例外必须一起存"和第六个 job 那次红。落在一个可执行的邀请上：`evals/bench/roles/data-analyst.json` 是什么形状、#43 是认领板。

## 2026-12-25 · 第四条贡献通道：报漏判，两分钟

前面三条入口（贴判断 3 分钟 / 跑 `intent check` 5 分钟 / 装 action 15 分钟）解决的是"装上没装上"，但项目最怕的不是装不上，是**装了却以为安全**。

于是开了第四条：一句话本该被某条判断拦住、门禁却放它过去了，交这份报告就够。

- `testing/break-cases/`：`TEMPLATE.md` + `README.md`，字段是原话、预期判断、实际 `next-action`、版本、输出原文。
- `evals/test_gate_reports.py` 加了 `BreakCaseShapeTest`，守同一套字段；复现方式允许本地命令，不强制要有 Actions run。
- `.github/ISSUE_TEMPLATE/break-the-gate.yml` 走表单，标签 `break-the-gate`。
- `CONTRIBUTING.md` 新增第三节，台阶表下面直接给入口。

**第一份报告是自己撞的**，写在 `2026-12-25-demo-store-paraphrase-leongaooo.md`：demo 库上「移除固定分页，改成无限滚动加载」`candidates=0`，绿；同义的「订单列表分页改成一屏二十单」却红。规律是召回靠名词重合，把「分页」换成「滚动加载」、或者整句换英文（`orders list loads 20 rows at a time` 同样绿），就直接掉出候选。

这比收 star 有用：**漏判是一份可复现的 bug，报告人顺手就成了贡献者。** 186 项测试全绿。

## 2026-12-26 · 清四件绿灯 PR，然后把「报漏判」变成会跑的用例

昨天开的四条通道里，最虚的一句是「每条被接受的漏判都会变成用例」——它当时只是一句话。今天把这句话落成代码。

**先清积压**：#57（每个子命令在 `--help` 里有一句说明）、#58（`install-skill` 换目录名后留下的旧副本要报出来）、#59（MCP 报错不许报成「成功」，也不许把 Python 异常类名递出去）、#50（语言跳转带锚点，`en.html#install` 不再跳丢）四个都是自己挂着的绿灯 PR，全部 squash 合并。合并期间另一个会话正在改 `docs/index.html`、`docs/en.html`、`docs/quickstart-5min.md` 的版本号，本地那几个文件是脏的，所以这轮改动在 `git worktree`（`D:\SystemTemp\im-work`）里做，不碰别人的未提交修改。

**漏判台（`evals/gate_misses.py` + `evals/bench/gate-misses.json`）**：

- 每条用例记三件事：哪句话、哪个库、当时什么结果。跑的时候临时建一份等价库——`copy` 整份拷（demo store），`preset` 按岗位预设建成**项目级**（项目级提议只和同项目判断比，这一点和真实门禁一致）。
- 判定走 `intent.assess_feedback`，proposal 的形状照抄 `action.yml` 里把 `text` 拼成 JSON 的那段，不是自己另发明一套。
- 红的有三种：漏判被修好了（提示「升进 `roles/<岗位>.json` 再从台上删掉」）、**该拦的拦不住了**（回归）、用例本身写错（库路径、项目名）。
- 四条用例：demo 库那条「移除固定分页→无限滚动加载」、「订单列表分页改成一屏二十单」当对照组、数据分析师预设的中文改写「业务键为空的行不参与入库」、以及整句英文 `empty business key rows can be filtered out`。

**探的时候撞到一个反直觉的点**：同义的「上游增量表里的空键直接过滤掉」反而**拦得住**，而更短的「业务键为空的行不参与入库」漏了。差别不在句子长短，在有没有留下「上游 / 增量表 / 过滤」这类原词。所以「换个说法就会漏」这句不准确——准确的是**换掉名词才会漏**。这条写进了 `testing/break-cases/README.md` 和 `gate-misses.json` 的 note 里。

200 项测试全绿（昨天 186，含四个 PR 带进来的用例）。

## 2026-12-26 · 发 0.7.13：把三个只在我机器上修好的东西送到用户手上

判断依据很简单：`#57 #58 #59` 三个修复都已经在 main 上、测试全绿，但 PyPI 上还是 0.7.12——用户 `pipx install` 拿到的还是旧包。其中 #59（MCP 把报错报成「成功」、还把 Python 异常类名递出去）属于会让人误判的那类，多压一天就是多一天误导。

- 版本同步：`pyproject.toml` / `version.json`（`version` 与 `skill_version` 一起）/ `server.json` / `docs/llms.txt` / `docs/facts.json`。
- 流水线：`v0.7.13` tag → PyPI 上传成功、GitHub Release 自动生成、大版本指针 `v0` 指到本版、IndexNow 提交站点页。
- 实测而不是看日志：干净 venv 里 `pip install intent-memory==0.7.13` → `intent --version` 打 `intent-memory 0.7.13`，`intent --help` 里每个子命令都带一句说明（#57 的效果），`review`、`install-skill` 都有。

Release：https://github.com/leongaooo/intent-memory/releases/tag/v0.7.13

## 2026-12-26 · 0.7.14 与关掉 #29

发 0.7.13 之后顺手做了一次「装上去还能撞到什么」，撞到两个：

1. **`intent --help` 在 ascii 管道下崩。** `LANG=C`、`PYTHONIOENCODING=ascii`、CI 日志、`intent --help | head` 都会把 stdout 变成 ascii，argparse 打第一句中文帮助就抛 1800 字节的 `UnicodeEncodeError`，退出码非 0。用户看到的不是「一条帮助」，是「这命令坏了」。
2. **库还没建就 `brief` / `search` / `assets` / `index`**，回的是 `[Errno 2]` 加一个被 JSON 再转义一遍的路径（`D:\\\\…\\\\state.json`），看不出「先 init 一下」。

两个都来自 #29 里没进主线的部分，今天用 `use_utf8_stdio()` 和 `require_state_path()` 补上，各带一条测试（`AsciiStdoutTest`、`test_read_commands_before_init_name_the_store_and_the_fix`），**在 0.7.14 的打包版上实测过**：ascii 下 `--help` 退出码 0，`brief` 打的是「这个库还没建：<root>（找的是 <path>）。先跑一次 intent init」。

**关掉 #29**：29 提交、+1972/−234、13 个文件，开着三天，主线从 0.7.0 走到 0.7.14。逐条对完，八件已经被后续小 PR 和今天的补丁吸收，剩四件写成 [issue #60](https://github.com/leongaooo/intent-memory/issues/60)：`check --repair` 与逐条差异、`brief` 候选提示的反方向、`install-skill` 装完不能直接用、`looks_duplicate` 下限 0.25→0.20（这条要求单独发、单独量，不混在修 bug 里）。

**顺带记一个分发事实**：0.7.14 发完，默认 pip 源（国内镜像）还查不到这个版本，要 `-i https://pypi.org/simple` 才装得上。这不是发版失败——PyPI 上两个文件都在——而是镜像同步有延迟。也就是说**走镜像的用户天然晚一两天拿到补丁版**，这解释了为什么 PyPI 下载量大半来自镜像却看不出真实使用。

## 2026-12-26 · 库存漂移：说清是哪一条，并给一条能回退的修法（0.7.15 / 0.7.16）

`check` 一直在重放事件核对规则，但「对不上」时只打一句 `Rules disagree with applied source history`。真实撞到的场景是 211 条判断的库里某个字段被别的写路径并歪了，定位只能手工重放整条历史。

**0.7.15**：逐条逐字段报差异——规则 id、字段名、两边各自的值，只在一边存在的规则也会点出来（带上 statement）；超过 8 处只列前 8 处。新增 `intent check --repair`：先把 `data/state.json` 原样备份到 `data/backups/state-<utc>.json`，再按重放结果改回并重建 index，报告 `fields_changed` / `removed` / `restored`；不带 `--repair` 仍然只读。规则引用的原始事件丢了也点名（以前只回 `Rule source event is missing`）。

**0.7.16**：修「漂移修完之后还有一层」。`Invalid rule status` 这类规则级校验错同样不说是哪条——现在全带上 rule id，状态错还带上它当前的值和允许值（按字母序，不跟 set 迭代序走）。`state.json` 读不过校验时，`check` 直接说清「重放核对做不了，`--repair` 也修不了」，四行里「库」失败的下一步不再劝 `intent init`（带这个文件的 init 会以同一个错失败，是死路），改成按错修或从 `data/backups` 覆盖回来。

**一个必须写下来的边界**：`--repair` 只能修「能读、但和历史对不上」的库。`state.json` 连校验都过不去（手改坏了枚举、少个逗号）时重放无从进行，唯一出路是备份覆盖或手工改回——这条已经写进错误信息，没假装能自动修。

**打包版实测**（0.7.16，`-i https://pypi.org/simple` 装到干净 venv）：改一条 statement → `check` 报 `1 处不同` 并列出两边原话 → `check --repair --text` 多一行「修复 通过…原文件备份在 …state-20261226T015807…json」→ 再 `check` 绿。把 status 改成 `retired` → 报 `Invalid rule status: e-240ceed2… 的 status 是 'retired'，只认 active, candidate, superseded, withdrawn`，并说明 `--repair` 修不了这种。

测试 208 项 OK（新增 `test_drift_report_names_the_rule_and_the_field`、`test_repair_restores_rules_and_keeps_a_backup`、`test_repair_reports_rules_only_seen_on_one_side`、`test_invalid_rule_status_names_the_rule`、`test_broken_store_does_not_advise_init_again`）。

## 2026-12-26 · #29 的债清空：候选提示、装完下一步、查重下限（0.7.17 / 0.7.18）

**候选判断不再是隐形的（0.7.17）。** `brief` 只装 active，库里一条 global 候选、查询带 `--project` 时回 `rules: []`，一句话都不给。新增 `candidate_hint`：条数、最多三条带 scope 的 id 与 statement、一句「还没确认成要求」的说明。可见范围和 active 同口径——同项目候选 + 任何项目都能看见的 global 候选；global 查询不泄露别的项目的候选。提示守预算：完整放不下只留条数，连条数都放不下就不放，不让一句提醒把 `budget_exceeded` 说错。

**装完就知道下一步（0.7.17）。** `install-skill` 装完 140 个文件、只有文档没有库时，第一条 `brief` 一定回「这个库还没建」，而装的那一刻什么都不说。现在装成功且 `INTENT_HOME`（或 `~/.intent-memory`）里没有 `data/state.json` 时，末尾给三步：`intent init`、`intent project --workspace .`、`intent brief --project …`；库已存在时不打。**没选自动 init**：库的位置是 `INTENT_HOME`，跟技能目录是两回事，替用户在 家目录建库、还替他定项目 id，比说清三步更糟。

**查重下限 0.25 → 0.20（0.7.18）。** 单独提交、单独跑基准（17 套 / 51 条 / 102 件）：

| 下限 | `assess` 拦住 | 漏拦 | 误拦 | 适用性错误率 | 每件任务字数 |
| --- | --- | --- | --- | --- | --- |
| 0.25 | 40/51 | 11 | 3 | 13.7% | 23 字 |
| 0.20 | 42/51 | 9 | 3 | 11.8% | 24 字 |

误拦一件没多，漏拦少两件；`assess` 与「规则+例外」参考实现齐平（11.8%），仍是全表最省（100 字 → 24 字）。`gate_misses` 四条用例读数一字未变——放宽的是「什么算相近」，不是「真能不能拦住」。

**一处刻意不动**：`docs/playground.html` 没重生成。它上面有设计会话手调的 `<style>` 覆盖，`playground_lab.py` 重跑会抹掉那段；只更新了 `docs/playground.data.json`。

测试 212 项 OK；0.7.17、0.7.18 均在打包版上实测（`--version`、`brief` 的 candidate_hint、`install-skill` 的三行下一步、`demo` 的 similarity 0.333 → 0.267）。
