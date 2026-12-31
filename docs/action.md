# 在 CI 里拦住“改回旧口味”的 PR

一句话：把一句话提案丢进去，让它对着你的判断库查一遍；撞上已经定过的判断就红，逼人回来看一眼。

已上架 Marketplace：[intent-memory judgment gate](https://github.com/marketplace/actions/intent-memory-judgment-gate)（Code quality / AI Assisted）。

**不想碰任何文件**：点 [intent-memory-gate-demo](https://github.com/leongaooo/intent-memory-gate-demo) 的 **Use this template**，副本第一次提交就会跑——一个 job 红在一个真实冲突上，一个绿在没冲突的句子上。看完不合用就删，成本比你读完这份文档低。

```yaml
- uses: leongaooo/intent-memory@v0
  with:
    root: .intent
    text: 订单列表每页 20 条
    project: demo-orders   # 库里那条判断所属的项目 id
```

`v0` 是大版本指针，每次发版跟着移动（`publish.yml` 里那步 `Move the major version pointer` 干的）。要不可变就钉死 `@v0.7.36` 或 commit SHA——安全要求高的仓库应该钉 SHA，这是 GitHub 对自己的建议，也是这里的建议。

## 六十秒先试一次

`root: demo` 会用包自带的小库（三条 demo 判断），不用先整理自己的库。项目 id 自动取 demo 库里的 `demo-orders`，不用写：

```yaml
- uses: actions/checkout@v4
- uses: leongaooo/intent-memory@v0
  with:
    root: demo
    text: 订单列表每页 20 条，和系统默认保持一致
```

这句和 demo 里的「订单列表默认每页 50 条」冲突，所以这一步会失败，summary 里会给出相似度、命中的判断原文和一句“要么改代码，要么找 owner 复盘”。

同一句话想在本地先看一遍，不用推 CI：

```bash
intent gate --demo --text "订单列表每页 20 条，和系统默认保持一致" --report .
```

`--demo` 用包自带的那三个判断，不用建库；要对自己仓库里的判断问，去掉 `--demo` 换 `--project <id>`。它和上面这步走同一条路（只读），红/绿、撞上哪条、相似度都会打出来；`--report` 还会按 `testing/break-cases/TEMPLATE.md` 填好一份可提交的报告，给目录时文件名也按 CI 认的规矩起（日期-那句话-署名）。

## 真正接自己的库

库就是一个目录，含 `data/state.json`。两种放法：

1. **提交进仓库**（推荐给团队共享的规则）：`mkdir -p .intent && cp -R ~/.intent-memory/data .intent/data`，然后 `root: .intent`。好处是规则的变更也走 PR，看得见。
2. **从 artifact 恢复**：在别的 job 里 `intent export` → 传 artifact → 这个 job 解包后 `root` 指向它。适合库里有不想公开的内容。

## 输入

| input | 默认 | 说明 |
|---|---|---|
| `root` | `.intent` | 库目录；`demo` 用内置小库 |
| `input` | 空 | 提案 JSON 路径，格式同 `intent assess --input`；优先级高于 `text` |
| `text` | 空 | 一句话提案，action 现场拼成 proposal JSON |
| `project` | `default` | `text` 模式下提案归属的项目 id；`root: demo` 时自动取 demo 库的 `demo-orders` |
| `fail-on` | `review_existing` | `never` = 只报告不红；`strict` = 库缺失也红 |
| `version` | 空 | 固定 PyPI 版本（如 `0.7.36`）；空 = 最新 |
| `python` | 空 | 指定解释器；空 = 自动找 `python3` / `python` |

## 输出

| output | 含义 |
|---|---|
| `next-action` | `review_existing` 表示撞库；`record_new_evidence` / `record_proposal` 表示没撞；`no_store` 表示仓库里还没有库，这次没得比 |
| `candidates` | 撞上几条 |

Step summary 里永远有一张表：相似度、scope、命中的判断原文。

**库还不存在时不红。** 新仓库第一次接进来，`root: .intent` 往往还是个空目录——这时候 step 写一条 `no_store` 的说明并成功退出，因为“还没建库”是设置状态，不是发现。想让缺库也红，写 `fail-on: strict`。

## 它不做什么

- **它不是定理证明器。** 判定靠词面相似度和 query coverage，换个说法的同一条判断可能漏；所以 `fail-on: review_existing` 是“让人回来看一眼”，不是“自动否决”。
- **误红的量级**（`evals/gate_bench.py`）：基准里 20 条规矩配 35 句提案，该拦的拦下 68%、该放的红了 30%——但那 10 句该绿的是故意挑难的，句句塞了常见词。换一组 15 句日常无关改动（换 logo、改错别字、加暗色开关这类），误红 7%，一句。默认仍留 `review_existing` 就是这个理由：日常改动很少被挡，撞库时确实值得看一眼；真觉得吵，改 `fail-on: never` 先观察一周，把误判按 summary 里那行 `--report .` 报回来。
- 它不改你的库（只读，`assess` 不写状态）。
- 不替你决定合不合。撞库时正确动作通常是：改代码，或者把旧判断正式 supersede 掉——后者要走一次 `intent assess` + 你点头。

## 和 ADR、规则文件的区别

把决策写成一份文档、再配一段能跑的检查（lint 规则、`*.rules.ts`、策略文件），这条路已经有人走了，而且在“能写成代码”的判断上它更硬：条件能用一行表达，就该写成规则，让 CI 直接红。

留下来的是写不成代码的那类决定，下面三件事规则文件给不了：

- **例外。** “下单超时 8 秒，离线批处理除外”写不进一行正则。这里比的是判断连同它的条件、例外一起，问的是“这条还成不成立、被什么替代了”。
- **原话。** 一条判断要有本人说过的原话才准写进库（`intent authorize` 那一关）。文档可以事后补，补完没人追得出它是谁定的。
- **沉默。** 没有相近判断时它返回 `record_new_evidence`，不拿最像的一条凑数——误红比漏判更容易让人把闸门关掉。

一句话分工：能写成规则的写规则；这里留的是那种“定过一次、后来又被悄悄改回去”的决定。

这三件事跑起来是什么样： [同一句话，三种取法](experiment-exception.html) 用一条“接口超时 8 秒、离线批处理除外”的判断，把 rules file、写成检查、`gate` 三条路的返回摆在一起，命令可原样复跑。

## 边界怎么写（照抄就行）

量过 167 个仓库的 228 个规则文件（[数字在这里](note-rules-that-say-unless.html)）：26.2% 的规则写了适用条件，**3.5% 写了失效边界**。想让那条边界活得比自己久，加两行就够：

```
- 订单列表每页 50 条。
  条件：后台列表页；导出走的是另一条全量分页
  例外：运营批量导出（一次三千单）不受此限
  因为：20 条一页时运营要翻 150 页（2025-11 反馈原文）
```

三行各自回答后来者会问的一个问题：**什么时候适用、什么时候不适用、凭什么**。第三行最容易漏，也最贵——漏了「因为」，下一个人只觉得 20 更保守，顺手改回去，还引经据典；漏了「例外」，导出那条路会被这条上限卡死，而没有任何一行代码看得出来。

写完自问一句：**如果我是反例，我会怎么反驳这句话？** 答得出来，就把答案写成「例外」那行；答不出来，说明这句话还不是判断，是偏好——偏好别进规则文件，也别进库。

分工：能被一行正则或策略表达的（`timeout > 8`）写进规则文件，让 CI 直接红；边界是一句话、代码里写不进去的（离线批处理要跑几分钟），用 `intent learn` 连同条件、例外和原话一起进库。判断库这边写一次要过 `authorize`，所以它天生比规则文件难混进猜测。

你手上已经有一条这样的边界？贴出来就行：[`examples/boundaries/`](../examples/boundaries/README.md) 一个 JSON 文件，或者走 [表单](https://github.com/leongaooo/intent-memory/issues/new?template=boundary.yml)；每条都会进 `assess` 的测试语料。自己用，`intent import boundary --input 那条.json` 一条命令就进库，缺理由或缺例外会被整条拒绝。

## CI 里踩过的坑

- `intent check` 的退出码跟着 `usable` 走（0.7.3 起）。快速自检：`intent check | jq '.ok, .usable'`——管道里没有终端，默认就输出 JSON（没有 `--json` 这个参数）。
- 0.7.5 起库没提交不再是失败：summary 写 `no_store` 并通过；要它红就 `fail-on: strict`。（0.7.4 及更早会直接 `::error::` 退出 1。）
- `root: demo` 只给 `text:` 就够了：项目 id 自动取 demo 库里的 `demo-orders`，写了别的 id 才会 `Unknown project`。
- Windows runner 上一律用 action 内部的 venv，别依赖全局 `python`。

## 用它换一条真实证据

在你自己的仓库里跑出一次红，把 Actions run 的链接贴到 [gate report 表单](https://github.com/leongaooo/intent-memory/issues/new?template=gate-report.yml) 就行——**该红没红比红更有价值**，那是 bug，当天修。这个表单是给外部的人用的最短路径，比写一整份内测报告省事。

想把报告合进仓库、署自己的名，走 [`testing/gate-reports/`](../testing/gate-reports/README.md)：一个模板文件、一个 run 链接、一段 summary 原文，CI 检查格式。
