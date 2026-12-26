# 漏判报告：本该红，却绿了

这一栏收项目最怕的一种结果：**一句话明明撞上了某条判断，门禁却放它过去了。**

判定靠词面重叠加 query coverage，不靠语义推理。把提案换个说法、换成英文、换掉一半词汇，就可能落到阈值以下——
于是一次绿色运行让人以为安全。这种漏判比错红严重得多：错红会让你多看一眼，漏判让你直接合并。

## 怎么交一份

1. 复制 [`TEMPLATE.md`](TEMPLATE.md)，文件名按 `日期-仓库或库-你的GitHub名.md`，放本目录，开 PR。
2. 或者把同样内容贴进 [break the gate 表单](https://github.com/leongaooo/intent-memory/issues/new?template=break-the-gate.yml)，我按原文补进仓库、署你的名。

两分钟够。真正的门槛不是格式，是**你得记得一句话被谁拦过**。

## 什么算一份好报告

| 必须写 | 为什么 |
| --- | --- |
| 用的哪一版（`@v0` / `@v0.7.12` / SHA） | 版本不同，阈值和检索都可能变 |
| 复现方式（run 链接，或本地那条命令） | 唯一不能编的东西 |
| 原话，不要润色 | 润色过的句子会把漏判藏回去 |
| 预期撞上的那条判断，原样引 | 没有预期，绿就没法判断是漏判还是本来就不该红 |
| 实际 `next-action` 与 summary 原文 | 相似度、`candidates` 这些数字是修漏洞的线索 |

## 收下之后会怎样

每条被接受的漏判都会变成 `evals/bench/gate-misses.json` 里的一条用例，由 `evals/gate_misses.py`
在每次 CI 上真的跑一遍：

- 还是漏 → 安静，它就待在那张台子上；
- 哪天被修好了 → CI 红一次，提示把它升进 `evals/bench/roles/<岗位>.json` 当正式用例，然后从台子上删掉；
- 本来该拦的现在拦不住了 → 也红，这是回归。

**也就是说，你报的那句话以后不会再漏。** 合并时文件 H1 署你的名，WEEKLY 里记一次。

现在的台子上有四条（两条真漏判、一条对照、一条整句换英文），`python -X utf8 evals/gate_misses.py`
就能看全表。

## 已有报告

- [`2026-12-25-demo-store-paraphrase-leongaooo.md`](2026-12-25-demo-store-paraphrase-leongaooo.md)：demo 库、`@v0.7.12`，
  「移除固定分页，改成无限滚动加载」`candidates=0`，绿——第一个被自己抓到的漏判

## 两条约定

- 私有仓库可以只贴输出文字，业务话术按需脱敏，库名写 `private-store`。
- 报告是事实：原话、原输出、原版本。评价放 Discussion。
