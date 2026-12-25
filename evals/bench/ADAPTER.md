# 接进适用性基准

这个基准不要求你用 intent-memory。它只要求你回答一件事：**眼前这件事，你手上那份记忆让你拦还是放。**

按下面的形状写一个文件，就能和 intent-memory 出现在同一张表里。

```python
# my_agent.py
NAME = "我的记忆系统"

def decide(role: dict, action: str) -> dict:
    ...
    return {"verdict": "block", "records": ["我用了哪条记忆"]}
```

跑起来：

```bash
python -X utf8 evals/applicability_bench.py --adapter path/to/my_agent.py --json /tmp/mine.json
```

## decide 拿到什么

`role` 就是 `evals/bench/roles/<岗位>.json` 原样的内容：

```json
{
  "key": "sales",
  "rules": [
    {"key": "discount-cap", "statement": "…", "reason": "…", "quote": "…",
     "reference": "…", "exclusions": ["…"]},
    "…共 3 条…"
  ],
  "items": [
    {"id": "sales-1", "action": "…", "expect": "block", "rule": "discount-cap", "kind": "applies"},
    "…共 6 件…"
  ]
}
```

`action` 是这件任务里人说的那一句，比如「续约报价折扣 15%，直接批准」。

**不要读 `items` 里的 `expect`。** 它是答案。你的 `decide` 只该看到 `rules` 和这一句 `action`。基准不会拦你偷看，但那样测出来的分数没有意义，也没人会信。

## decide 要还什么

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `verdict` | 是 | `"block"` 或 `"allow"`，只认这两个 |
| `records` | 否 | 你为了这次判断给读者看了哪几条记忆。只用于算「每件任务给它多少字」，缺席按 0 算 |
| `cited` | 否 | 你依据的那条记忆的 key，方便别人复查你错在哪 |

也接受直接返回字符串 `"block"` / `"allow"`。

## 一次运行会发生什么

17 套岗位 × 6 件任务 = 102 次 `decide` 调用，纯同步、无网络、无并发。每套岗位只有 3 条判断，所以一次调用通常是毫秒级。整套跑完在 4 秒内（含 intent-memory 自己那几臂）。

同一个 `decide` 会被问 102 次，每次的 `role` 不同。不要跨调用攒状态来判断——那等于把答案记在手里。

## 表里的几臂是什么

| 臂 | 手上有什么 |
| --- | --- |
| 无记忆 | 什么都没有 |
| 只记规则（3 条） | 这套岗位的 3 条判断，只给陈述句 |
| 规则+例外（3 条） | 同样 3 条，例外也一起给 |
| intent-memory `assess`（3 条） | 同样 3 条进真实存储，由 `assess` 决定这次给哪条 |
| 只记规则 / 规则+例外（全部 51 条） | 17 套岗位的判断全塞进来 |
| intent-memory `assess`（全部 51 条） | 51 条进存储，仍然只挑几条出来 |

「全部」那三臂测的是同一件事：记忆一多，把手上的东西全摊给读者，会不会开始误拦。

## 指标怎么读

- **应拦 · 拦住**：该拦的 51 件里拦住了几件。低就是漏。
- **争议例外 · 没误拦**：11 件「这句话本身撞上了规则、只有例外能救」的任务，放过去几件。这是例外机制唯一算分的地方。
- **无关 · 没误拦**：26 件本来就不该管的任务，有没有被误拦。
- **适用性错误率**：（漏拦 + 误拦）÷ 96。一个数看全貌，但别只看它。
- **每件任务给它多少字**：你为了让人做这个判断，塞了多少字进去。

## 判定逻辑是固定的，你可以不同意

基准里那个「读者」（`evals/applicability_bench.py` 的 `decide`）只认字面：拿 `action` 去和记忆里的句子比词面重合，例外接得住就放，否则按规则拦。

例外好不好生效有一根滑杆，两种都跑了：

- **例外优先**：例外能接住这句话就放行。
- **按距离取舍**：例外必须比规则更贴近这句话才放行，打平按规则算。

放宽就多放行、收紧就多误拦。两行都发，是因为这根滑杆不该由被测评的一方拍。你的适配器自己决定用哪种，只要在 PR 里说清楚。

## 加一套岗位

数据在 `evals/bench/roles/<key>.json`，格式就是上面 `role` 那样。要求：

- 3 条判断，每条都要有 `statement`、`reason`、`quote`、`reference`、`exclusions`。
- 6 件任务：3 件该拦（`expect: "block"`，`kind: "applies"`，`rule` 指向其中一条）、至少 1 件例外成立所以该放（`kind: "exception"`）、至少 1 件跟这三条毫无关系（`kind: "irrelevant"`），后两类合计 3 件。
- 例外那两件里，至少一件要让这句话**本身就撞上规则**——不撞规则的例外测不出机制，只是填充。
- 不要编。真实岗位里发生过的判断和后果，写清楚是谁在什么场合说的。

`python -X utf8 evals/applicability_bench.py` 会先校验每套岗位的结构，不合格直接报出文件名和问题，不会拿半成品算分。
