# demo-store

三个合成判断，用来让人不写一行代码就看见一次真实命中。它们不是任何人的真实项目记录，是把体验页里那三条原样搬了过来。

```bash
git clone --depth 1 https://github.com/leongaooo/intent-memory && cd intent-memory

# 1. 库里现在有什么
python3 -X utf8 scripts/intent.py --root examples/demo-store brief --project demo-orders

# 2. 拿一句「把接口超时从 5 秒调到 30 秒」去查
python3 -X utf8 scripts/intent.py --root examples/demo-store assess --input examples/demo-store/proposal.json
```

第二条命令的返回里，`candidates[0].statement` 是「接口超时不能超过 8 秒」，`similarity` 是 0.267，`exclusions` 里写着离线批处理不受限制。体验页上那个命中，就是这条命令跑出来的。

`data/authorization.json` 里 `enabled` 是 `false`：这个库只读。要往里写，先按 `references/learning-policy.md` 打开授权，再跑 `learn`。

## 第三态不在这三条里

你把「把夜间对账任务的接口超时从 60 秒提到 120 秒」丢给 `assess`，**0.7.18 之后它会撞上**：相似度 0.182、覆盖率 0.235，靠「重合词 ≥ 2 且覆盖率 ≥ 0.20」这条线过，`next_action` 是 `review_existing`。这正是查重下限从 0.25 放到 0.20 换来的——同一件事换一种说法，现在不静默了。

真正还安静的是整批词都错开的那类：把「夜间对账跑两分钟也行」丢进去，返回的是 `candidates: []`。它和判断「接口超时不能超过 8 秒」一个词都不重，和例外「离线批处理任务不受此限制」只重一个「跑」字，第二遍查重也过不了 0.20 的线。这个库是词项对齐的，换整批词它就安静，这一点在 README 的「限制」里写着。

体验页上那个第三态，讲的是另一件事：那半句「离线批处理不受此限」从来没写进任何文件，agent 手里只有聊天里剩下的半句，于是很守规矩地把 8 秒用在夜间批处理上。要复现它，做法是往库里 `learn` 一条只写一半的判断，而不是拿这句话去查。
