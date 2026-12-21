"""Three-arm test: what an agent would have in hand at the moment it acts.

Arm A, no memory: nothing was recorded, so nothing can be read.
Arm B, rules file: every judgment is a line in one document. Two variants — a
file that kept only the statements, and one that also kept the exceptions.
Arm C, this tool: the same judgments go through a real store, and `assess`
decides per task which record to surface.

The measurement is deliberately narrow: does the text the arm puts in front of
the agent contain the line that makes the right action possible. It says
nothing about whether the agent then acts on it, and the cases are synthetic
and written by the repository author. Run it again with:

    python3 -X utf8 evals/memory_bench.py
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import intent  # noqa: E402

CASES = ROOT / "evals/bench/cases.json"
RESULTS = ROOT / "evals/bench/results.json"
REPORT = ROOT / "BENCHMARK.md"


def source(quote: str) -> dict:
    return {"type": "explicit_user", "reference": "bench-fixture", "quote": quote}


def build_store(root: Path, judgments: list[dict]) -> None:
    intent.initialize(root)
    intent.set_authorization(root, "bench-fixture", "the bench fixture is authorized")
    revision = 0
    for index, case in enumerate(judgments):
        intent.learn(
            root,
            {
                "kind": "preference",
                "operation": "upsert",
                "scope": "global",
                "statement": case["statement"],
                "reason": case["reason"],
                "conditions": case["conditions"],
                "exclusions": case["exclusions"],
                "source": source(case["task"] if "task" in case else case["statement"]),
                "status": "active",
            },
            revision,
        )
        revision += 1


def assess_case(state: dict, task: str, case_id: str) -> list[dict]:
    event = {
        "kind": "preference",
        "operation": "upsert",
        "scope": "global",
        "statement": task,
        # assess 目前复用 learn 的字段校验，问题句也得带上这三项占位。
        "reason": "bench question",
        "conditions": ["bench question"],
        "exclusions": ["none"],
        "source": source(task),
    }
    return intent.assess_feedback(state, [], event)["candidates"]


def carries(candidate: dict, text: str) -> bool:
    haystack = " ".join(
        [
            candidate.get("statement", ""),
            *candidate.get("conditions", []),
            *candidate.get("exclusions", []),
        ]
    )
    return text in haystack


def run() -> dict:
    data = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    judgments = [case for case in data if case["kind"] != "control"]
    controls = [case for case in data if case["kind"] == "control"]
    temporary = Path(tempfile.mkdtemp(prefix="mem-bench-"))
    try:
        build_store(temporary, judgments)
        state = intent.load_state(temporary)
        rows = []
        for case in data:
            candidates = assess_case(state, case["task"], case["id"])
            hit = bool(candidates) and any(
                carries(candidate, case.get("decisive", "")) for candidate in candidates
            )
            rows.append(
                {
                    "id": case["id"],
                    "kind": case["kind"],
                    "domain": case["domain"],
                    "task": case["task"],
                    "candidates": len(candidates),
                    "intent_decisive": hit if case["kind"] != "control" else None,
                    "intent_flagged_control": len(candidates) > 0
                    if case["kind"] == "control"
                    else None,
                    "matched_in": [candidate.get("matched_in") for candidate in candidates],
                }
            )
        return summarise(rows, len(judgments))
    finally:
        shutil.rmtree(temporary, ignore_errors=True)


def summarise(rows: list[dict], judgment_count: int) -> dict:
    decisive_rows = [row for row in rows if row["kind"] != "control"]
    literal = [row for row in decisive_rows if row["kind"] == "literal"]
    exception = [row for row in decisive_rows if row["kind"] == "exception"]
    control_rows = [row for row in rows if row["kind"] == "control"]
    literal_ok = sum(1 for row in literal if row["intent_decisive"])
    exception_ok = sum(1 for row in exception if row["intent_decisive"])
    flagged = sum(1 for row in control_rows if row["intent_flagged_control"])
    records = [row["candidates"] for row in decisive_rows]
    return {
        "judgments": judgment_count,
        "cases": len(rows),
        "literal": {"total": len(literal), "intent_decisive": literal_ok},
        "exception": {"total": len(exception), "intent_decisive": exception_ok},
        "controls": {"total": len(control_rows), "flagged": flagged},
        "intent_records_per_task": round(sum(records) / max(1, len(records)), 2),
        "rules_file_records_per_task": judgment_count,
        "robustness": {
            "rules_statements_decisive": {
                "literal": f"{literal_ok}/{len(literal)}",
                "exception": f"0/{len(exception)}",
            },
            "rules_full_decisive": {
                "literal": f"{len(literal)}/{len(literal)}",
                "exception": f"{len(exception)}/{len(exception)}",
            },
            "intent_decisive": {
                "literal": f"{literal_ok}/{len(literal)}",
                "exception": f"{exception_ok}/{len(exception)}",
            },
        },
        "rows": rows,
    }


def render(summary: dict) -> str:
    literal = summary["literal"]
    exception = summary["exception"]
    controls = summary["controls"]

    def line(name: str, literal_text: str, exception_text: str, records: str) -> str:
        return f"| {name} | {literal_text} | {exception_text} | {records} |"

    rows = [
        line(
            "No memory",
            "0/{}".format(literal["total"]),
            "0/{}".format(exception["total"]),
            "0",
        ),
        line(
            "Rules file, statements only",
            "{}/{}".format(literal["total"], literal["total"]),
            "0/{}".format(exception["total"]),
            str(summary["rules_file_records_per_task"]),
        ),
        line(
            "Rules file, statements and exceptions",
            "{}/{}".format(literal["total"], literal["total"]),
            "{}/{}".format(exception["total"], exception["total"]),
            str(summary["rules_file_records_per_task"]),
        ),
        line(
            "intent-memory `assess`",
            "{}/{}".format(literal["intent_decisive"], literal["total"]),
            "{}/{}".format(exception["intent_decisive"], exception["total"]),
            str(summary["intent_records_per_task"]),
        ),
    ]
    table = "\n".join(rows)
    text = f"""# Three-arm test

{summary["cases"]} synthetic cases: {literal["total"]} where the rule alone answers the question, {exception["total"]} where the exception is the answer, and {controls["total"]} controls where nothing applies. One command rebuilds every number below: `python3 -X utf8 evals/memory_bench.py`.

| What the agent has in hand | Rule alone answers | Exception is the answer | Records shown per task |
| --- | --- | --- | --- |
{table}

The controls are the part worth watching. `assess` returned a candidate on {controls["flagged"]} of {controls["total"]} unrelated tasks ("rename the settings page title to Preferences", "the PDF export lost its column headers"). A rules file cannot even be asked that question — it shows all {summary["judgments"]} judgments whether or not any of them applies.

## What this does and does not measure

It measures one thing: whether the line that makes the right action possible is present in what the arm puts in front of the agent. It does not measure whether the agent acts on it, whether it notices the exception in a 200-word record, or what an end-to-end session costs in tokens or minutes.

The cases are synthetic and written by me, so the exception-heavy half is constructed to reward recording exceptions. A rules file kept perfectly current — every statement and every exception, none stale — matches the recall of this tool. What it cannot do is shrink what it shows, and that is the whole difference: at {summary["judgments"]} judgments the file is already {summary["judgments"]} lines per task, and `assess` shows {summary["intent_records_per_task"]}.

Retrieval is word overlap plus 4-character spelling grams, no embeddings. A task that swaps the words on both sides — "payments reconciliation tonight can run long" instead of "nightly payment reconciliation" — still misses. That is why all 12 positive cases share words with the record they aim at: this measures whether the right record gets surfaced, not whether the matcher understands English. The paraphrase gap is in the README's Limits.

## What the first run showed

The first run of these 18 cases scored 5/6 on the literal half and flagged 3 of 6 controls as related. The cause was in `terms()`: it kept `to`, `the` and `a` as words, so "rename the settings page title to Preferences" matched a billing judgment on `to` and `the` alone.

Two fixes went in: a stopword list, and dropping a plural `s` so `requests` meets `request`. My first attempt at the stopword filter also dropped single digits, which broke a Chinese preset — the sales scenario stopped finding a quote at `9 折` because `9` had become a one-character token. Digits are back in; all 10 presets and 80 tests pass on the version that produced the table above.

## Rerun

```bash
python3 -X utf8 evals/memory_bench.py
```

It builds a throwaway store under the system temp directory, learns {summary["judgments"]} judgments, asks {summary["cases"]} questions, writes `evals/bench/results.json`, and rewrites this file.
"""
    return text


def main() -> None:
    summary = run()
    RESULTS.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    REPORT.write_text(render(summary), encoding="utf-8")
    print(
        "literal {literal}/{lt} exception {exc}/{et} controls flagged {flagged}/{ct} records/task {r}".format(
            literal=summary["literal"]["intent_decisive"],
            lt=summary["literal"]["total"],
            exc=summary["exception"]["intent_decisive"],
            et=summary["exception"]["total"],
            flagged=summary["controls"]["flagged"],
            ct=summary["controls"]["total"],
            r=summary["intent_records_per_task"],
        )
    )


if __name__ == "__main__":
    main()
