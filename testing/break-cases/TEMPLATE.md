# [漏判] 一句话写这里：<你的那句话>

- 用的哪一版：v0.7.12（或 `@v0` / SHA）
- 复现方式：https://github.com/<you>/<repo>/actions/runs/123456 （或本地命令）
- 检查的那句话：`text: 原话照抄，不要润色`
- 预期撞上的判断：`订单列表默认每页 50 条`（demo store，项目 demo-orders）
- 实际 next-action：`record_new_evidence`
- candidates：0

## 为什么我认为它该红

一句话：这句话如果合进去，哪条已经定过的事就被改回去了，代价是什么。

## summary 原样贴

```
### intent-memory: `record_new_evidence`

No recorded judgment collides with this proposal.
```

## 我试过的改写（可选）

同一个意思换了几种说法、哪些红了哪些没红。这一段对修检索最有用，但别为了凑它去试。
