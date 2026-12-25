# 每周记一次：真实的数字、修了什么、缺什么

新的一条写在最上面。数字都来自 `pypistats` 与 GitHub API，不挑好看的写。
**下载量不等于人数**：`null` 平台那部分基本是 CI 和镜像，所以这里同时给拆出来的真实系统分布。

---

## 2026-12-25 · 第一周

**数字**

| 项 | 值 | 说明 |
|---|---|---|
| PyPI 日下载 | 452（12-24） | 其中 `null` 类目约一半，属 CI/镜像 |
| 真实系统分布 | Darwin / Linux / Windows 各每天几十 | 这三类才是人 |
| 周下载 | 1850 | 同上，含镜像 |
| stars | 0 | 没变过 |
| forks | 5 | 其中 5 个零改动 fork，访谈 issue #31 无人回 |
| 外部测试报告 | 1 | Ubuntu 24.04，[`testing/reports/2026-12-25-linux-ubuntu2404-exitliqllm.md`](testing/reports/2026-12-25-linux-ubuntu2404-exitliqllm.md) |
| 外部抓到的 bug | 1（已修） | JSON 模式退出码 0 而结论是不可用 |
| 外部写的职业场景 | 3 | 法务 #5、测试 #8、AI 产品实习 #10 |

**这周发了什么**

- 0.7.1：四行验收 + 一键安装深链 + 每宿主一页说明 + 首跑一次性提示。
- 0.7.2：`intent check` 在终端默认给四行表，`--text` 管管道；facts/收录页同步。
- 0.7.3：外部报告驱动的修复——JSON 加 `usable`、退出码与结论一致、空库也出四行；`intent --version`。
- 开了 [`testing/reports/`](testing/README.md)（模板 + CI 格式校验）与六个内测位置 [#34–#39](https://github.com/leongaooo/intent-memory/issues/40)。

**还缺什么**

- 五个内测位置空着：Windows #34、macOS #35、宿主钩子 #37、MCP 客户端 #38、文档对照 #39。
- 职业场景只有 9 套，其中 3 套是别人写的；数据分析那套还挂着 [#12](https://github.com/leongaooo/intent-memory/issues/12)。
- 零门槛的“贴一条判断”通道本周才开：[judgment 表单](https://github.com/leongaooo/intent-memory/issues/new?template=judgment.yml)。

**下周看什么**

1. 有没有第二份外部报告（尤其 macOS 或 Windows）。
2. #36 的报告人是否用 0.7.3 复验——第一份“修完复验”记录。
3. 判断通道有没有收到 1 条真人内容（哪怕不完美）。
