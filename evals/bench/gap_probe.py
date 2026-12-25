"""先量一下：再把一套预设加进基准，会把「差距」吃掉多少。

基准的守卫线是「参考实现的适用性错误率要明显低于只记规则」，现在按 2 分（0.02）判。
每加一套预设就多 6 件案例，案例的形状会改变两臂的错误率。这个脚本在真加进去之前，
先用候选数据跑一遍「加进去之后守卫还过不过」，省掉「合完才发现榜塌了」那一轮。

用法：
    python evals/bench/gap_probe.py evals/bench/roles/data-analyst.json
    python evals/bench/gap_probe.py roles/data-analyst.json --roles-dir evals/bench/roles

退出码：0 = 加进去后守卫仍过；1 = 会把它顶翻；2 = 数据不合格。
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUARD_GAP = 0.02


def load_bench():
    spec = importlib.util.spec_from_file_location(
        "applicability_bench", HERE.parent / "applicability_bench.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules["applicability_bench"] = module
    spec.loader.exec_module(module)
    return module


def arms_of(bench, roles):
    summary = bench.run(roles)
    intent = summary["arms"]["intent"]
    rule = summary["arms"]["rule"]
    return {
        "roles": len(roles),
        "items": intent["items"],
        "intent": intent["aer"],
        "rule": rule["aer"],
        "gap": round(rule["aer"] - intent["aer"], 3),
        "margin": round(rule["aer"] - intent["aer"] - GUARD_GAP, 3),
        "contested": f"{intent['contested_pass']}/{intent['contested_total']}",
    }


def show(label, stats):
    print(
        f"{label}：{stats['roles']} 套 / {stats['items']} 件 · "
        f"assess {stats['intent'] * 100:.1f}%（只记规则 {stats['rule'] * 100:.1f}%）· "
        f"差距 {stats['gap'] * 100:.1f} 分 · 余量 {stats['margin'] * 100:+.1f} 分 · "
        f"争议例外 {stats['contested']}"
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("candidate", help="候选岗位卡 json")
    parser.add_argument(
        "--roles-dir", default=str(HERE / "roles"), help="现有岗位卡目录"
    )
    args = parser.parse_args(argv)

    bench = load_bench()
    roles = bench.load_roles(Path(args.roles_dir))
    extra = json.loads(Path(args.candidate).read_text(encoding="utf-8"))
    problems = bench.validate_role(extra, Path(args.candidate).name)
    if problems:
        print("数据不合格：" + "".join(f"\n  - {p}" for p in problems), file=sys.stderr)
        return 2

    before = arms_of(bench, roles)
    after = arms_of(bench, roles + [extra])
    show("现在", before)
    show("加进去", after)

    taken = round(after["gap"] - before["gap"], 3)
    new_items = len(extra["items"])
    print(f"这套案例吃掉的差距：{taken * 100:+.1f} 分（{new_items} 件，每件约 {taken / new_items * 100:+.2f} 分）")
    if after["margin"] <= 0:
        more = max(1, round(before["margin"] / max(abs(taken) / new_items, 1e-6)))
        print(
            "结论：加了就不过。要么别让它进基准（只上体验页），要么改案例把差距拉回来；"
            f"按这个形状，现有余量只够再进 {more} 件同类案例。"
        )
        return 1
    print(f"结论：加了还过，剩余余量 {after['margin'] * 100:.1f} 分。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
