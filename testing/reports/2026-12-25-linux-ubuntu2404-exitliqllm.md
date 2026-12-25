# Ubuntu 24.04.5 LTS · pipx · 2026-12-25

报告提供者：[@exitliqllm](https://github.com/exitliqllm)（原文见 [#36](https://github.com/leongaooo/intent-memory/issues/36)，由维护者按原文整理，未改结论）

- 版本：0.7.2（`pipx list` 确认）
- 系统：Ubuntu 24.04.5 LTS，x86_64，隔离的 Linux 测试环境
- Python：3.12.3（pipx 1.22.0）
- 安装：`pipx install intent-memory`
- 宿主：未接
- 耗时：约 10 分钟（含排查空库）

## intent check 原样输出

第一次（空 `HOME`、未设 `INTENT_HOME`、在源码目录外），伪终端和重定向各跑一次，退出码 1，**没有四行，只有一句**：

```text
{"error": "Store is not initialized. Compare --root and INTENT_HOME with the client configuration before running init on a new store."}
```

执行 `intent init`（退出码 0）后，同一目录伪终端再跑（仅把临时工作目录替换为 `~/code/demo`），退出码 1：

```text
库   通过    0 条，revision 0
项目  失败    ~/code/demo 没登记到任何项目；下一步：intent project --name PROJECT --workspace "~/code/demo"
钩子  失败    项目没登记，钩子不会输出；下一步：先登记项目并写入第一条判断，再跑 intent check --text
技能  不适用    没装（只用 MCP 的宿主不需要）；下一步：intent install-skill
结论  不可用：项目（~/code/demo 没登记到任何项目）
```

## 接宿主时的表现（没接就删掉这一节）

未接宿主。

## 结论

安装成功、库可读；项目没登记，所以项目和钩子未通过。**报告里的第二个发现是 bug**：不改配置接着跑 `intent check > result.json`，退出码变成 0、顶层 `ok: true`，但 `integration.verdict` 仍是「不可用：项目」。用脚本只看退出码或 `ok` 会判反。

## 卡住的地方

1. 空库第一次跑 `intent check` 只给一句 error JSON，拿不到四行——与“一条命令回答装没装通”的说法不一致。
2. 管道模式下退出码与 `ok` 不反映 `verdict`（同上）。
3. 两处都已在 0.7.3 修：空库也出四行（`库` 行给 `intent init`）；JSON 增加 `usable` 字段，退出码与它一致。
