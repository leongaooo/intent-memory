# intent-memory-gate-demo · 门禁报告 · 2026-12-25

- 用的哪一版：`leongaooo/intent-memory@v0.7.5`（同一 run 里还有一份写 `@v0` 的）
- 跑在哪：GitHub Actions ubuntu-latest，公开仓库
- run 链接：https://github.com/leongaooo/intent-memory-gate-demo/actions/runs/51747225627
- 库：`root: demo`（包自带的 demo 库，`demo-orders` 项目，4 条判断）
- 检查的那句话：`订单列表每页 20 条，和系统默认保持一致`

## 期望 vs 实际

- 你预期它会撞上哪条判断：`订单列表默认每页 50 条`
- 实际 `next-action`：`review_existing`
- 相似度和 scope（summary 表格里那两列）：`0.333` / `project`

## summary 原样贴

```
### intent-memory: `review_existing`

| similarity | scope | recorded judgment |
|---|---|---|
| 0.333 | project | 订单列表默认每页 50 条 |

Fix the code, or review the judgment with the owner — do not merge past it silently.
```

## 结论

红了并且点对了判断：`订单列表每页 20 条` 撞上 demo 库里那条 50 条的判断，job 按设计失败。

## 意外的地方

同一 run 里另外三个 job 也值得看，因为它们分别代表三种第一次：

- `fresh`（`日志保留 30 天，超期自动清理`）→ `record_new_evidence`，通过。说明没撞的时候不会乱红。
- `pointer` 是唯一写 `@v0` 的 job，通过——大版本指针每次发版都会挪，不跑一次不知道它烂没烂。
- `nostore` 故意不传 `root`（这个仓库里没有 `.intent`），结果是 `no_store` 并通过。0.7.4 之前这里是路径错误退出 1，第一眼会被当成门禁坏了。

想复现：Use this template → 你的副本第一次提交就会跑出这四个 job。
