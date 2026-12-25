# [漏判] 移除固定分页，改成无限滚动加载

- 用的哪一版：v0.7.12（本地 `action.yml` 的 gate 步骤，`INPUT_ROOT=demo`）
- 复现方式：`python -X utf8 .launch/action-test.py --demo "移除固定分页，改成无限滚动加载"`
- 检查的那句话：`text: 移除固定分页，改成无限滚动加载`
- 预期撞上的判断：`订单列表默认每页 50 条`（demo store，项目 `demo-orders`）
- 实际 next-action：`record_new_evidence`
- candidates：0

## 为什么我认为它该红

「每页 50 条」是分页参数本身定过的事。把分页整个换成滚动加载，等于把这条判断的前提删掉——
比把 50 改成 20 更彻底，却比它更容易漏过去。

## summary 原样贴

```
### intent-memory: `record_new_evidence`

No recorded judgment collides with this proposal.
```

## 我试过的改写（可选）

同一个意思换了几种说法，只有一部分红：

| 说法 | 结果 |
| --- | --- |
| 把订单列表每页条数改成二十条 | 红，`review_existing` |
| 列表默认一页显示20个订单 | 红，`review_existing` |
| 订单列表分页改成一屏二十单 | 红，`review_existing` |
| 订单列表改成滚动加载，不再分页 | 红，`review_existing` |
| **移除固定分页，改成无限滚动加载** | **绿，`candidates=0`** |
| orders list loads 20 rows at a time | 绿，`candidates=0` |

规律很清楚：凡是保留了「订单列表 / 分页 / 每页」这类原词的都红，把「分页」换成「滚动加载」、
或者整句换语言的，就直接掉出候选。这说明候选召回是靠名词重合召回的，动词和句式改写救不回来。
