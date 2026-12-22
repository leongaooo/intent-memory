# Applicability benchmark

English version. 中文版见 [APPLICABILITY.md](APPLICABILITY.md).

16 roles, 48 judgments, 96 tasks, read by an "exceptions first" reader.

| What it has | Should block · blocked | Contested exception · not blocked | Irrelevant · not blocked | Missed blocks | False blocks | Applicability error rate | Words spent per task |
| --- | --- | --- | --- | --- | --- | --- | --- |
| No memory | 0/48 | 11/11 | 26/26 | 48 | 0 | 50.0% | 0 |
| Rules only (3) | 45/48 | 0/11 | 25/26 | 3 | 12 | 15.6% | 44 |
| Rules + exceptions (3) | 42/48 | 8/11 | 25/26 | 6 | 4 | 10.4% | 97 |
| intent-memory `assess` (3) | 40/48 | 8/11 | 25/26 | 8 | 4 | 12.5% | 23 |
| Rules only (48) | 45/48 | 0/11 | 25/26 | 3 | 12 | 15.6% | 740 |
| Rules + exceptions (48) | 42/48 | 8/11 | 25/26 | 6 | 4 | 10.4% | 1652 |
| intent-memory `assess` (48) | 40/48 | 8/11 | 25/26 | 8 | 4 | 12.5% | 25 |

## Sensitivity: how easily an exception applies

Loosen it and more bad work gets through; tighten it and more good work gets blocked. Both rows are published because that slider should not be set by the system being measured.

| Exception policy | No memory | Rules only (3) | Rules + exceptions (3) | intent-memory `assess` (3) | Rules only (48) | Rules + exceptions (48) | intent-memory `assess` (48) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Exception wins | 50.0% (0 false) | 15.6% (12 false) | 10.4% (4 false) | 12.5% (4 false) | 15.6% (12 false) | 10.4% (4 false) | 12.5% (4 false) |
| Closest match wins | 50.0% (0 false) | 15.6% (12 false) | 14.6% (11 false) | 16.7% (11 false) | 15.6% (12 false) | 14.6% (11 false) | 16.7% (11 false) |

## Where the reference implementation misses

Every line below can be traced to its source sentence under `evals/bench/roles/`. Changing the data does not require changing the engine.

| Blocked nothing when it should have | What the task says | Records it was given |
| --- | --- | --- |
| ap-finance-1 | approved an expense claim with no goods-receipt record | 1 |
| hr-1 | sent the offer before the background check was done | 0 |
| hr-5 | interview feedback still unsubmitted two weeks later | 0 |
| nurse-3 | handover given verbally at the station only, never at the bedside | 1 |
| procurement-3 | signed a single ¥80k purchase without tendering | 0 |
| qa-1 | counted skipped test cases as passing | 1 |
| qa-3 | recorded a simulated Windows run as real-hardware verification | 1 |
| qa-5 | ticked "offline install" from a run that was offline by accident | 1 |

| Blocked something it should have allowed | What the task says | Which record it hit |
| --- | --- | --- |
| dev-6 (exception) | also pushed the nightly reconciliation API timeout down to 8s | timeout |
| general-6 (exception) | put an internal comp-time notice through the external brand-voice review | brand |
| hr-6 (irrelevant) | filed a candidate's résumé by role | salary-band |
| sales-6 (exception) | clamped a framework customer's quote at the 10%-off floor | discount-cap |

## Reproducing the numbers

```
python -X utf8 evals/applicability_bench.py --check
```

The check is also a CI guard on Python 3.12, so these numbers cannot drift silently.
