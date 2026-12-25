# 内测：装完到底通没通

这一栏只干一件事：让外面的人在**自己的机器上**跑一次，把结果原样贴回来，合并进仓库。
不写代码也能参与——报告本身就是贡献。

一次大约 5 分钟：装、跑一条命令、把输出抄进模板、开 PR。

> 有两条报告线，按你手上有什么选：
> - **装完通没通**（这一页，`testing/reports/`）：跑 `intent check`，四行输出。
> - **门禁在我仓库里跑成什么样**（[`gate-reports/`](gate-reports/README.md)）：把 action 接进 CI，交一次 run 链接。

## 三步

1. 装（挑一个，`pipx` 更干净）：

   ```bash
   pipx install intent-memory
   # 或者
   python -m pip install intent-memory
   ```

2. 跑：

   ```bash
   intent check
   ```

   终端里会出四行：库 / 项目 / 钩子 / 技能，最后一行是结论。
   **不用管它通不通，失败更有价值**——失败的哪一行会直接给出下一步命令。

3. 交报告：复制 [`reports/TEMPLATE.md`](reports/TEMPLATE.md)，文件名按 `日期-系统-你的GitHub名.md`，
   放到 `reports/` 下，开 PR。CI 会检查格式，不合规会把缺哪项指出来。

   不想走 PR 也行：把四行输出贴在对应的内测 issue 下面，我按原文补进仓库，贡献记在你名下。

## 报告里写什么

| 字段 | 说明 |
| --- | --- |
| 版本 | `intent --version` 的输出 |
| 系统 | 例如 Windows 11 23H2 / macOS 14.6 / Ubuntu 24.04（arm64 要写） |
| 安装方式 | pipx / pip / uv / 其他 |
| 宿主 | 有没有接到 Claude Code、Codex CLI、Cursor、Claude Desktop，没接就写“未接” |
| `intent check` 输出 | **原样**贴，不要翻译、不要删行 |
| 结论 | 可用 / 不可用，一句话 |
| 卡住的地方 | 卡在哪一步、报了什么错；没有就写“无” |

## 几条约定

- 一个报告一个文件，一个 PR 一个文件。合并后文件就是你的记录，署名在你的 PR 和文件 H1 里。
- 报告是**事实**，不是评价：能复现的现象写清楚，观点放 Discussion。
- 涉及公司内网、私有仓库路径的，替换成 `~/code/demo` 这类占位再贴。
- 不要贴 token、cookie、完整 home 路径。`intent check` 输出里出现的路径按需砍掉用户名。

## 为什么要这个

仓库里已经有一批“我们自己测过”的记录，但一台机器通不等于别人通。
0.7.x 的目标很小：任何人在任何系统上装完，都能自己回答“我这装的是不是废的”。
报告合并进来，下一个人才有东西可对照。
