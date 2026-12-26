"""已知漏判台：把 testing/break-cases 里被接受的报告钉成会跑的用例。

一条漏判报告的价值不该停在「知道了」。这里每条 case 都记下三件事——
哪句话、哪个库、当时什么结果——然后每次都真的跑一遍：

    状态和记录一致 → 安静
    漏判被修好了 → 红，并且指路：把它升进 roles/<岗位>.json，别再留在这张台上
    本来该拦的现在拦不住了 → 红，这是回归

台上留着的每一条都是明说的债，不是藏起来的 bug。README 里那句「报的那句话
以后不会再漏」就是靠这张台子兑现的。

    python -X utf8 evals/gate_misses.py
    python -X utf8 evals/gate_misses.py --json
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import intent  # noqa: E402

CASES = ROOT / "evals/bench/gate-misses.json"
CASES_KEY = "cases"
EXPECTATIONS = ("miss", "catch")
REQUIRED = ("id", "line", "store", "project", "expect", "report")


def load_cases(path: Path = CASES) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data.get(CASES_KEY) or [])


def validate_case(case: dict) -> list[str]:
    problems = []
    for field in REQUIRED:
        if not case.get(field):
            problems.append(f"缺字段 {field}")
    if case.get("expect") not in EXPECTATIONS:
        problems.append(f"expect 只能是 {' / '.join(EXPECTATIONS)}")
    store = case.get("store") or {}
    if store.get("kind") not in ("copy", "preset"):
        problems.append("store.kind 只能是 copy（整份库）或 preset（岗位预设）")
    elif not (ROOT / str(store.get("path"))).exists():
        problems.append(f"store.path 不存在：{store.get('path')}")
    report = case.get("report")
    if report and not (ROOT / str(report)).exists():
        problems.append(f"report 指向的文件不存在：{report}")
    return problems


def build_store(case: dict, work: Path) -> Path:
    """按 case 里写的库，在临时目录里造一份等价的。"""
    store = case["store"]
    source = ROOT / store["path"]
    target = work / case["id"]
    if store["kind"] == "copy":
        shutil.copytree(source, target)
        return target
    preset = json.loads(source.read_text(encoding="utf-8"))
    project = case["project"]
    target.mkdir(parents=True)
    intent.initialize(target)
    intent.set_authorization(target, "gate-misses", "漏判用例已授权写入")
    # 项目级提议只和同项目判断比，所以预设也建在项目级——跟真实门禁一致。
    intent.register_project(
        target,
        argparse.Namespace(
            id=project,
            name=project,
            intent="gate-misses 用例库",
            workspace=[str(target)],
            expected_revision=None,
        ),
    )
    revision = intent.load_state(target).get("revision", 0)
    for rule in preset["rules"]:
        intent.learn(
            target,
            {
                "kind": "project-decision",
                "operation": "upsert",
                "scope": "project",
                "project_id": project,
                "statement": rule["statement"],
                "reason": rule["reason"],
                "conditions": ["本项目范围内"],
                "exclusions": list(rule.get("exclusions") or []),
                "source": {
                    "type": "explicit_user",
                    "reference": rule["reference"],
                    "quote": rule["quote"],
                },
                "status": "active",
            },
            revision,
        )
        revision += 1
    return target


def proposal(line: str, project: str) -> dict:
    """和 action.yml 里把 text 拼成 proposal 的形状一致。"""
    return {
        "kind": "project-decision",
        "operation": "upsert",
        "scope": "project",
        "project_id": project,
        "statement": line,
        "reason": "proposed in CI",
        "conditions": ["proposed by a pull request"],
        "exclusions": ["not yet agreed by the owner"],
        "source": {"type": "explicit_user", "reference": "CI proposal", "quote": line},
        "status": "active",
    }


def read_case(case: dict, work: Path) -> dict:
    store = build_store(case, work)
    state = intent.load_state(store)
    result = intent.assess_feedback(state, [], proposal(case["line"], case["project"]))
    top = result["candidates"][0] if result["candidates"] else None
    next_action = result["next_action"]
    matched = (next_action == "record_new_evidence") == (case["expect"] == "miss")
    return {
        "id": case["id"],
        "expect": case["expect"],
        "next_action": next_action,
        "candidates": len(result["candidates"]),
        "top": top.get("statement") if top else None,
        "similarity": top.get("similarity") if top else None,
        "matched": matched,
    }


def run(cases: list[dict] | None = None) -> list[dict]:
    rows = []
    work = Path(tempfile.mkdtemp())
    try:
        for case in cases if cases is not None else load_cases():
            row = read_case(case, work)
            row["line"] = case["line"]
            row["report"] = case.get("report")
            rows.append(row)
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return rows


def format_rows(rows: list[dict]) -> str:
    lines = [f"{'用例':<28} {'预期':<6} {'实际':<22} 候选  最像的那条"]
    for row in rows:
        mark = "  " if row["matched"] else "✗ "
        lines.append(
            f"{mark}{row['id']:<26} {row['expect']:<6} {row['next_action']:<22} "
            f"{row['candidates']:>4}  {row['top'] or '—'}"
        )
    drift = [row for row in rows if not row["matched"]]
    if not drift:
        lines.append(f"\n{len(rows)} 条全部和记录一致：漏判还是漏判，该拦的还拦得住。")
        return "\n".join(lines)
    lines.append("")
    for row in drift:
        if row["expect"] == "miss":
            lines.append(
                f"✗ {row['id']}：已经拦住了（{row['top']}，{row['similarity']}）。"
                f"把它从这张台子升进 roles/ 里的岗位套，然后删掉这条记录。"
            )
        else:
            lines.append(
                f"✗ {row['id']}：该拦却没拦（{row['next_action']}）。这是回归，"
                f"报告见 {row['report'] or 'testing/break-cases/'}。"
            )
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="给机器看的 JSON")
    args = parser.parse_args()
    cases = load_cases()
    problems = [(case.get("id") or "?", p) for case in cases for p in validate_case(case)]
    if problems:
        for name, problem in problems:
            print(f"{name}: {problem}", file=sys.stderr)
        return 2
    rows = run(cases)
    if args.json:
        print(json.dumps({"rows": rows}, ensure_ascii=False, indent=2))
    else:
        print(format_rows(rows))
    return 0 if all(row["matched"] for row in rows) else 1


if __name__ == "__main__":
    raise SystemExit(main())
