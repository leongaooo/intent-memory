"""一条真问题到底带多少条判断：brief 的体量，与把整份库都塞进去的体量。

`BENCHMARK.md` 的三臂测试用的是 12 条合成判断，量的是"该不该出现的判断出现了
没有"。这里量另一件事，而且要在**任意一份真库**上量：同一句任务描述，
`build_brief` 会带几条、多少字符；把整份库按两种写法全塞进去又是多少字符。

两种全量基线都要给，因为它们对应两种真会被用的做法：
- 只写 statement（规则文件的最小写法）；
- statement + reason + conditions + exclusions（一个维护得很勤的规则文件）。

限额写清楚：字符数不是 token 数；全局判断按设计无条件带上，所以库越大这一段的
占比越高；这里只量"带进去多少字"，不量 agent 是否真照着做。

用法：`python -X utf8 evals/brief_cost.py [--root <库>] [--project <id>]`。
不给 `--root` 就用 `default_root()`（`INTENT_HOME` → 仓库根 → `~/.intent-memory`）；
不给 `--project` 就按当前目录认（跟 CLI 一个认法），认不出时只带全局判断。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)

# 八句都是"下一句真会被写下来"的任务描述：四句该有判断，四句该没有。
QUERIES = [
    "给导出加一个新的过滤条件",
    "订单列表要不要改分页",
    "重命名设置页标题",
    "今晚的对账要跑很久",
    "发版前检查什么",
    "README 第一屏太长",
    "给 gate 加一条新规则",
    "把 API 错误码改成中文",
]


def statements_only(rules: list[dict]) -> str:
    return "\n".join("- " + r["statement"] for r in rules)


def full_records(rules: list[dict]) -> str:
    lines = []
    for r in rules:
        parts = ["- " + r["statement"]]
        if r.get("reason"):
            parts.append("  因为：" + r["reason"])
        if r.get("conditions"):
            parts.append("  什么情况：" + "；".join(r["conditions"]))
        if r.get("exclusions"):
            parts.append("  例外：" + "；".join(r["exclusions"]))
        lines.append("\n".join(parts))
    return "\n".join(lines)


def measure(state: dict, queries: list[str], project_id: str | None = None,
            limit: int = 5, budget: int = 6000) -> dict:
    """纯函数：逐句跑 build_brief，跟两种全量基线对比；不读盘、不写盘。"""
    active = [r for r in state["rules"] if r["status"] == "active"]
    globals_ = [r for r in active if r["scope"] == "global"]
    base_stmt = len(statements_only(active))
    base_full = len(full_records(active))
    rows = []
    for query in queries:
        brief = intent.build_brief(state, [], query, project_id, limit=limit, budget=budget)
        encoded = json.dumps(brief, ensure_ascii=False, separators=(",", ":"))
        rows.append({
            "query": query,
            "rules": len(brief["rules"]),
            "chars": len(encoded),
            "deferred_count": brief["deferred_count"],
            "budget_exceeded": brief["budget_exceeded"],
            "truncated_by": brief.get("truncated_by"),
        })
    return {
        "rules_active": len(active),
        "rules_global": len(globals_),
        "baseline_statements_chars": base_stmt,
        "baseline_full_chars": base_full,
        "rows": rows,
        "median_rules": statistics.median(r["rules"] for r in rows),
        "median_chars": statistics.median(r["chars"] for r in rows),
        "max_chars": max(r["chars"] for r in rows),
        "budget_chars": budget,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="量 brief 在一份真库上带了多少条、多少字符")
    parser.add_argument("--root", default=None, help="库的位置（含 data/ 的那层）")
    parser.add_argument("--project", default=None, help="按哪个项目的判断算；缺省按当前目录认")
    parser.add_argument("--workspace", default=None,
                        help="按哪个目录认项目（缺省当前目录），跟 CLI 的认法一致")
    parser.add_argument("--limit", type=int, default=5, help="最多带几条项目判断（默认 5）")
    parser.add_argument("--budget", type=int, default=6000, help="字符预算（默认 6000）")
    args = parser.parse_args()

    root = Path(args.root) if args.root else intent.default_root()
    state = intent.load_state(root)
    workspace = args.workspace or os.getcwd()
    try:
        project_id = args.project or intent.resolve_project(state, None, workspace)
    except ValueError as exc:
        print(str(exc))
        print("换个目录或直接给 --project <id> 再跑一次。")
        raise SystemExit(2)
    result = measure(state, QUERIES, project_id, args.limit, args.budget)

    print(f"库 {root}")
    if args.project:
        print(f"项目：{args.project}")
    else:
        print(f"按目录 {workspace} 认出项目：{project_id or '没认出（这时只带全局判断）'}")
    print(f"在用的判断 {result['rules_active']} 条，其中全局 {result['rules_global']} 条"
          f"（全局无条件带上）")
    print(f"全量基线：只写 statement {result['baseline_statements_chars']} 字符，"
          f"带理由与例外 {result['baseline_full_chars']} 字符")
    print(f"brief 每句带 {result['median_rules']:.0f} 条（中位）、"
          f"{result['median_chars']:.0f} 字符（中位），最多 {result['max_chars']} 字符")
    print("")
    print(f"{'问题':<24}{'条数':>4}{'字符':>7}{'占全量':>8}  截断")
    for row in result["rows"]:
        share = row["chars"] / result["baseline_full_chars"] if result["baseline_full_chars"] else 0
        cut = row["truncated_by"] or "-"
        print(f"{row['query']:<24}{row['rules']:>4}{row['chars']:>7}{share:>7.0%}  {cut}")

    out = ROOT / "evals" / "bench"
    out.mkdir(parents=True, exist_ok=True)
    (out / "brief_cost.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\n写到 {out / 'brief_cost.json'}")


if __name__ == "__main__":
    main()
