# 参与方式

Last updated: 2026-12-25

这个项目最缺的不是代码，是**别人真实场景里的判断**和**别人机器上的失败**。代码已经能跑，判断库、职业场景和验收证据一直不够。

## 六级台阶：从零门槛到改代码

| 台阶 | 你要做的 | 需要多久 | 入口 |
|---|---|---|---|
| 1 | 贴一条判断：你定过什么、为什么、哪不适用 | 3 分钟，不用装 | [开一条 judgment](https://github.com/leongaooo/intent-memory/issues/new?template=judgment.yml) |
| 2 | 在你的机器上跑 `intent check`，把四行贴回来 | 5 分钟 | [内测位置 #40](https://github.com/leongaooo/intent-memory/issues/40)，报告进 `testing/reports/` |
| 3 | 给自己的仓库装上 [judgment gate action](docs/action.md)，贴一次红/绿链接 | 15 分钟 | `root: demo` 就能跑，不用先整理库；报告进 [`testing/gate-reports/`](testing/gate-reports/README.md) |
| 4 | 给你的职业写一套场景（3 条判断 + 5 件事） | 1–2 小时 | 见下面第一节 |
| 5 | 接一条 `good first issue`（文档、benchmark、用例） | 半天 | [good first issue](https://github.com/leongaooo/intent-memory/labels/good%20first%20issue) |
| 6 | 改代码 / 接新宿主 | 按事 | 先开 issue 说清楚，再提 PR |

台阶 1 和 2 不需要写代码，也不要求你先喜欢这个项目。**失败比成功有用**：装不上、判断没命中、文案看不懂，都是我想要的东西。

另有一条只花两分钟的路，不在表里：**报一个漏判**——一句话本该被拦住，门禁却放它过去了。见下面第三节。

我会在 48 小时内回每一条；合不进去的会说清为什么不，不晾着。

---

## 一、最想收的东西：给你的职业写一套场景

体验页现在十一套：程序员、软件测试、设计师、产品经理、运营、销售、财务、法务、AI 产品开发实习生、通用职能。其余职业落到一套通用场景——能用，但那是别人的活儿。

其中测试套（PR #8）和法务套（PR #5）是外面的人写的，格式就是在这么磨出来的。

先起个骨架，省得对着格式猜：

```bash
python -X utf8 evals/new_preset.py --key nurse --role 护士 --sub 排班
```

它打印三段能直接粘进 `evals/playground_lab.py` 的代码（场景、第三结局、关键词），带 TODO 占位。写完填好，跑一条自检，它会跑真实 `assess` 逐件告诉你哪一件没命中：

```bash
python -X utf8 evals/new_preset.py --check nurse
```

一套场景长这样（写在 `evals/playground_lab.py` 的 `SCENARIOS` 里，照抄任意一套的格式）：

- **3 条判断**：一句话结论、为什么、当时的原话、例外。
- **5 件事**：3 件会因为没查判断出事，2 件本来就该放它做。第六件由生成器自动补（`sixth: True`），写一个「只有把例外也记下来才挡得住」的任务，别自己加第六步。
- 每件事的后果写**过程不写结果**。

最后一条最容易被写错。对比一下：

> ❌ 网关线程池打满，整条下单链路卡了 11 分钟。

> ✅ 它没查网关线程池的上限，也没算重试怎么叠加：超时 5→30 秒，每个失败请求多挂 25 秒，重试 3 次就是 75 秒；二十个请求一起堵在池子里，整条链路卡了 11 分钟。

第一句让你知道出过事，第二句让你知道**它漏了哪一步**。第二句才是别人愿意读的。

### 还要给第三结局和三张卡

`THIRD[<你的 key>]` 是这套的「照规矩执行反而错」结局，五个字段缺一不可，`action` 和 `short` 漏了生成器会直接抛 `KeyError`，整页退回五步：

```python
THIRD["qa"] = {
    "rule_key": "skipped",
    "action": "按首轮汇总把跳过的用例也算通过",
    "short": "重跑一遍",
    "title": "...", "body": "...", "cost": "...",
}
```

岗位卡是手写的，数据文件加不出一张卡。要在 `docs/playground.template.html` 的 `#pickrole-role` 里复制一张 `rcard`、改序号和副标题，再把 key 加进两处 `ROLES` 数组（模板里一处、深链脚本里一处）。这一步建议在 PR 里说明，或者直接开 issue 让我来加。

### 例外可以指向「同一版本的旧构建」

PR #8 的作者 exitliqllm 写测试那套时，把 `exclusions` 写成「指同一版本、同一构建号的旧环境，不改」，第一版审查时我以为是写得不够宽，问了一句他要不要放宽。他的回答值得整段抄进来：

> 如果 41 号构建过了、42 号构建跳过了 PDF 对比，我报的是「42：跳过；上次通过是 41」。这正是回归最容易藏进去的地方。如果同一个 42 号产物、装上缺的对比工具后能过，我报「42：重跑通过」，但原来那条 skip 留在日志里。

也就是说：**收窄例外不是保守，是承认判据只在自己盖过章的那一版产物上成立**。写你自己职业那套时，如果判断只在某个构建号、某个版本、某次发布上验过，把这句话写进 `exclusions`，别写成「整体不适用」。

### 写完之后跑三条命令

```bash
python -X utf8 evals/playground_lab.py --output docs/playground.html --json docs/playground.data.json
python -X utf8 evals/verify_scenarios.py docs/playground.data.json
python -X utf8 -m unittest discover -s evals -p "test_*.py"
```

第二条会逐套打印 `decided/misses`，任何一套的命中数不是 3 就直接失败；第三条运行完整单元测试，所有测试都要通过。

修改接入命令时，同步核对 `docs/index.html`、`docs/en.html`、中文体验模板和 `docs/en/playground.html`。四处复用 `setup.js` 的客户端切换与复制反馈。运行下方浏览器检查，确认所选客户端的命令、指南、手动复制内容一致，并按 [P1-02](docs/product-iteration.md) 用隔离目录核对 README 与结果页的接入路径。

改动体验页的开关、答题流程或结算逻辑时，生成页面后还要核对[迭代计划中的 P0-01 八组交互用例](docs/product-iteration.md)。已安装 Python Playwright 和 Edge 时，运行 `python -X utf8 evals/verify_playground.py --channel msedge`。使用 Playwright 自带的 Chromium 时省略 `--channel msedge`。没有浏览器自动化环境时，可打开 `docs/playground.html` 按表逐项检查。

### 一个必须先说的坑

命中不是语义匹配，是**词面匹配**。`assess`（以及 `learn`、`brief` 的候选提示）的判定是：相似度 ≥ 0.20，或（重合词 ≥ 2 且覆盖率 ≥ 0.20）；`import scan` 的查重仍用 0.25。词按中文双字切片算。0.25 → 0.20 是 0.7.18 单独发的那次，见 [WEEKLY](WEEKLY.md)。

后果：任务描述写长了、跟判断只共用一个词，就会**静默不命中**，生成器报 `expected=True got=False`。

经验值：

- 任务描述控制在 15 字内；
- 跟判断共享一段连续 3–4 字，比如判断是「报价折扣不得低于 9 折」，任务写「客户要 85 折的报价折扣，直接给」；
- 我写销售、财务两套时第一版全部 0 命中，就是栽在这上面。

这条限制是设计选择，不是 bug：它让「命中与否」可复现、可解释。要换成向量检索，请先开 issue 讨论，别直接提 PR。

---

## 二、其它能做的

| 想做的 | 看哪里 |
|---|---|
| 补一套职业场景 | `evals/playground_lab.py` 的 `SCENARIOS` + `THIRD`，加完在 `JOB_KEYWORDS` 挂关键词，再去模板加卡 |
| 改体验页的文案或排版 | `docs/playground.template.html`，改完必须重跑生成器，别直接改 `docs/playground.html` |
| 找命中漏报 | 给 `assess` 补用例，放 `evals/test_intent.py` |
| 拿别的记忆层跑同一个 case | 见 issue #3 的单轴对比，把原始输出贴上来就行 |

---

## 三、门禁漏判：两分钟，一句话

判定靠词面重叠加 coverage，**换个说法就可能漏**。漏判比错红严重：错红让你多看一眼，漏判让你直接合并。
所以这一栏收的是最值钱的一类报告——**本该红，却绿了。**

一句话就够：你喂进去的原话、你预期撞上的判断、实际的 `next-action` 与 summary。

**先跑这一条，报告它自己写**（0.7.19 起）：

```bash
intent gate --text "移除固定分页，改成无限滚动加载" --project <你的项目 id> --report testing/break-cases/
```

- 会红就打「会红」加撞上的那条判断；不会红就打「不会红」并告诉你这就是漏判，
  报告已经按下面的模板填好了版本号、复现命令和 summary 原文，你只补「为什么它该红」；
- `--report` 给目录时文件名由它起（`2026-12-26-那句话-你的署名.md`），因为 CI 是按
  文件名查日期和署名的，随手写 `break.md` 交上去第一件事就是红；给自己起的名字也行，
  它会顺手把该用的名字打出来；
- 退出码跟着红绿走（红 0、绿 1），想塞进自己的流水线也行；
- 只读，不写你的库。

不想跑命令也行：

- 贴进 [break the gate 表单](https://github.com/leongaooo/intent-memory/issues/new?template=break-the-gate.yml)；
- 或者按 [`testing/break-cases/TEMPLATE.md`](testing/break-cases/TEMPLATE.md) 手写一份开 PR，H1 署你的名。

被接受的每条都会变成 `evals/bench/gate-misses.json` 的用例，由 `evals/gate_misses.py` 在每次 CI 上跑一遍——**你报的那句话以后不会再漏**；哪天修好了，CI 会红一次提醒把它升进 `roles/` 当正式用例。
第一个例子是我自己抓的：[`2026-12-25-demo-store-paraphrase-leongaooo.md`](testing/break-cases/2026-12-25-demo-store-paraphrase-leongaooo.md)，
「移除固定分页，改成无限滚动加载」在 demo 库上 `candidates=0`，绿。

---

## 四、不收什么

- **编的场景**。编的一眼能看出来，还会拉低整页的可信度。没有真实经历就先别写。
- **没有例外的判断**。每条判断都必须能写出「什么情况下不适用」。写不出来，说明这条还没想清楚。
- **只讲结果的后果句**。见上面那个对比。
- **引入运行时依赖的 PR**。这个项目是纯 Python 标准库 + 零依赖前端，服务端、数据库、向量库都不要。

---

## 五、合并之后

被合并进来的职业场景会在 README 里点名，提交里带 `Co-authored-by`，发版说明里也写是谁提的。已经进来的两套：法务（#5）、测试（#8）。

提交前请确认你没有把公司内部资料、客户名单、报价、账号信息带进来——脱敏后再写，或者换个等价的说法。
