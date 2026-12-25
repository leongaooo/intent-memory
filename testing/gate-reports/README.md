# 门禁报告：在我自己的仓库里跑一次

`testing/reports/` 回答“装上了没通没通”；这一栏回答另一个问题：**把判断门禁接进我自己的 CI，
它到底红该红的地方、绿该绿的地方了吗。**

一次大约 5 分钟，也不用写代码：

1. 复制 [`TEMPLATE.md`](TEMPLATE.md)，文件名按 `日期-仓库名-你的GitHub名.md`，放在本目录下，开 PR。
2. 或者直接把 run 链接贴进 [gate report 表单](https://github.com/leongaooo/intent-memory/issues/new?template=gate-report.yml)，我按原文补进仓库，署名记在你名下。

## 什么算好报告

| 必须写 | 为什么 |
| --- | --- |
| 用的哪一版（`@v0` / `@v0.7.5` / SHA） | 大版本指针会动，说清版本才知道跑的是哪份代码 |
| run 链接 | 唯一不能编的东西，点开就能核对 |
| 检查的那句话 + 你预期撞上哪条判断 | 没有预期的“红”没法判断对错 |
| 实际 `next-action` 与 summary 原文 | 相似度、scope 这些数字要原样 |

**“该红没红”是最有价值的一份。** 判定靠词面相似度加 query coverage，换个说法就可能漏，
这类漏判比错误地红严重得多——它让人以为安全。

## 已有报告

- [`2026-12-25-gate-demo-collision-leongaooo.md`](2026-12-25-gate-demo-collision-leongaooo.md)：模板仓库那次，四个 job 各是什么结果，可以照着填

## 几条约定

- 私有仓库可以只贴 run 的摘要截图文字，把仓库名换成 `org/private-repo`；summary 里的业务话术按需脱敏。
- 报告是事实，不是评价：数字和输出原样，观点放 Discussion。
- 一个报告一个文件，一个 PR 一个文件。合并后文件 H1 署你的名。

CI 会检查格式（`evals/test_gate_reports.py`），缺 run 链接或 summary 会直接指出来。
