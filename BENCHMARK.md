# Three-arm test

18 synthetic cases: 6 where the rule alone answers the question, 6 where the exception is the answer, and 6 controls where nothing applies. One command rebuilds every number below: `python3 -X utf8 evals/memory_bench.py`.

| What the agent has in hand | Rule alone answers | Exception is the answer | Records shown per task |
| --- | --- | --- | --- |
| No memory | 0/6 | 0/6 | 0 |
| Rules file, statements only | 6/6 | 0/6 | 12 |
| Rules file, statements and exceptions | 6/6 | 6/6 | 12 |
| intent-memory `assess` | 6/6 | 6/6 | 1.33 |

The controls are the part worth watching. `assess` returned a candidate on 0 of 6 unrelated tasks ("rename the settings page title to Preferences", "the PDF export lost its column headers"). A rules file cannot even be asked that question — it shows all 12 judgments whether or not any of them applies.

## What this does and does not measure

It measures one thing: whether the line that makes the right action possible is present in what the arm puts in front of the agent. It does not measure whether the agent acts on it, whether it notices the exception in a 200-word record, or what an end-to-end session costs in tokens or minutes.

The cases are synthetic and written by me, so the exception-heavy half is constructed to reward recording exceptions. A rules file kept perfectly current — every statement and every exception, none stale — matches the recall of this tool. What it cannot do is shrink what it shows, and that is the whole difference: at 12 judgments the file is already 12 lines per task, and `assess` shows 1.33.

Retrieval is word overlap plus 4-character spelling grams, no embeddings. A task that swaps the words on both sides — "payments reconciliation tonight can run long" instead of "nightly payment reconciliation" — still misses. That is why all 12 positive cases share words with the record they aim at: this measures whether the right record gets surfaced, not whether the matcher understands English. The paraphrase gap is in the README's Limits.

## What the first run showed

The first run of these 18 cases scored 5/6 on the literal half and flagged 3 of 6 controls as related. The cause was in `terms()`: it kept `to`, `the` and `a` as words, so "rename the settings page title to Preferences" matched a billing judgment on `to` and `the` alone.

Two fixes went in: a stopword list, and dropping a plural `s` so `requests` meets `request`. My first attempt at the stopword filter also dropped single digits, which broke a Chinese preset — the sales scenario stopped finding a quote at `9 折` because `9` had become a one-character token. Digits are back in; all 10 presets and 80 tests pass on the version that produced the table above.

## Rerun

```bash
python3 -X utf8 evals/memory_bench.py
```

It builds a throwaway store under the system temp directory, learns 12 judgments, asks 18 questions, writes `evals/bench/results.json`, and rewrites this file.
