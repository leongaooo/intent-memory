# One sentence, three ways: does the exception come along?

The README says only one experiment is worth comparing memory layers on — **the moment a condition gets forgotten**. It is run below. Every command ships with the repo and is read-only.

The setup: the repo has decided exactly one thing.

> A synchronous request must not take longer than 8 seconds
> Condition: checkout HTTP calls
> Exception: offline batch jobs are not bound by it — those take minutes

Now someone proposes: **"the nightly reconciliation batch takes two minutes."**

## Three ways to ask

| Way | What comes back | What happens to that sentence |
|---|---|---|
| One line in `AGENTS.md` / `CLAUDE.md`, read by a person or grep | the rule | the exception sits elsewhere in the file; the reader may never reach it |
| Written as a check (regex, `*.rules.ts`, policy file): `timeout > 8` goes red | the threshold only | a two-minute batch goes red — the exception is invisible to that line of code |
| `intent gate --demo --text "夜间对账批处理要跑两分钟"` | the judgment with its condition and exception | `review_existing`: the exception is on screen for whoever looks |

Output of the third (0.7.35, key fields only):

```json
{
  "ok": true,
  "demo": true,
  "project_id": "demo-orders",
  "next_action": "review_existing",
  "candidates": 1,
  "top": {
    "statement": "接口超时不能超过 8 秒",
    "similarity": 0.154,
    "conditions": ["下单链路的同步 HTTP 接口"],
    "exclusions": ["离线批处理任务不受此限制，那类请求要跑几分钟"]
  }
}
```

Run it yourself:

```bash
pipx run --spec intent-memory intent gate --demo --text "夜间对账批处理要跑两分钟"
```

No store to build, no client to connect — `--demo` reads that bundled judgment.

## What this does not prove

- **It does not prove anyone else can't do it.** A person can annotate the rules file, or write `if is_batch_job: return`. Where a decision can be expressed as code, code is the harder check, and it should be used.
- **A rules file with every exception written down ties on recall.** In the [three-arm test](BENCHMARK.md) the right sentence still surfaces; the cost is 12 judgments laid out per question against 1.4 here. The difference is how much gets spread out, not whether it works.
- **It shows a different cost.** The first two ways depend on the writer remembering the exception and the reader reaching it. Here it travels with the answer.
- **It is not a pass.** `review_existing` still means a human looks; word-level similarity cannot read a semantic waiver, so the exception is put in front of the reviewer instead of being decided by machine.
- Word matching misses: the same decision phrased differently may not collide. Magnitude and how to reproduce are in [`action.md`](action.md), under “它不做什么”.
