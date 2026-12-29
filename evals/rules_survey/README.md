# How often do agent rule files say where the rule stops holding?

A measurement of 228 root rule files (`AGENTS.md` / `CLAUDE.md`) from 167
repositories with at least 500 stars. Every file is pinned to the HEAD commit it
was read at, so the numbers below can be recomputed without a token and without
depending on what those repos do next.

Run it again:

```bash
python evals/rules_survey/survey.py            # re-measure the pinned corpus
python evals/rules_survey/survey.py --discover # rebuild corpus.json from scratch
```

`survey.py` re-pins each file to the current HEAD, so a re-run measures the same
project list against newer commits. `measure.py` reads the pins already stored in
`corpus.json`, which is what makes a historical number reproducible.

## The headline

Rules are written with a **condition** far more often than with an **exception**.
Out of 7 079 stated rules, a fifth say *when* they apply, and about one in
twenty-eight says *where they stop applying*.

| unit | rules | condition | exception | reason | limit | limit with exception |
| --- | --- | --- | --- | --- | --- | --- |
| bullets | 7 079 | 1 854 (26.2%) | 251 (3.5%) | 134 (1.9%) | 173 (2.4%) | 15 (8.7%) |
| sentences | 19 806 | 3 813 (19.3%) | 424 (2.1%) | 294 (1.5%) | 275 (1.4%) | 8 (2.9%) |

Median rules per file: 16 (bullets), 44 (sentences). 52 of the 228 files contain
no countable rule at all.

The gap survives the choice of unit, which is the point of running both: splitting
into sentences lowers every share but does not change the shape. A rule file
written to steer an agent says *when* five to twelve times for every time it says
*unless*.

## Why the number is not a vocabulary artefact

The exception vocabulary is deliberately narrow (`unless`, `except`, `only when`,
`only for`, `other than`, `does not apply`, `除非`, `例外`, `除此之外`, `不适用`, …).
A second, much wider pattern (`only if`, `provided that`, `special case`,
`exemption`, `override`, `waive`, `特例`, `豁免`, …) adds 115 further bullet hits
that the narrow pattern missed. Even counting every one of them as a real
exception clause, the share reaches 366 / 7 079 = **5.2%**. The conclusion is
bounded, not assumed: the true share sits between 3.5% and 5.2%.

Limits are worse than exceptions. 173 rules carry a number with a unit or an
explicit ceiling; only 15 of them (8.7%) also say when that number does not apply.
A threshold without a stated boundary is the kind of rule that gets quoted back at
an agent months later in a situation nobody wrote down.

## What the counts do and do not claim

- They count *stated* exceptions. A rule file that encodes its boundary in prose
  elsewhere in the file is counted once, at the rule.
- `AGENTS.md` is not the only place boundary knowledge lives: review comments,
  issue templates and tests carry it too. This measures the file an agent is told
  to read first.
- A low share is not a moral failure. Most rules genuinely are unconditional. The
  question this survey answers is whether the file records the cases its own
  author already knows are exceptions — the ones that later arrive as a revert.
- Stars are a proxy for "a rule file someone else relies on", not for quality.

## Files

- `survey.py` — discovery (star list + code search), pinning, both extractions, report
- `measure.py` — re-measure the pinned corpus without moving any pin
- `corpus.json` — repo, path, stars, HEAD commit, size for all 228 files
- `rows.json` — per-file counts for both units, plus up to four exception samples

Regexes, thresholds and the ≥500-star cutoff live in `survey.py`; nothing else in
the repository depends on this directory, and `evals/test_rules_survey.py` fails
if the numbers in this file drift from `rows.json`.
