"""把体验页的十套预设导出成适用性基准的数据集。

预设是给人看的：一件一件演出来。基准是给分看的：每件任务只要一行
「该拦／该放」和它对应的那条判断。两边同一份内容，两个用途，所以这里
只做机械转换，不重新改写句子——改句子会让榜上的分数和体验页对不上。

    python -X utf8 evals/bench/import_presets.py

产物：evals/bench/roles/<key>.json，每套六件：
前五件来自预设的 steps，第六件来自 THIRD（那一件只有例外成立，故该放行）。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
LAB = ROOT / "evals/playground_lab.py"
OUT = HERE / "roles"


def load_lab():
    spec = importlib.util.spec_from_file_location("playground_lab", LAB)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def rules_of(scenario: dict) -> list[dict]:
    cards = []
    for key, rule in scenario["rules"].items():
        source = rule.get("source") or {}
        cards.append(
            {
                "key": key,
                "statement": rule["statement"],
                "reason": rule.get("reason", ""),
                "quote": source.get("quote", ""),
                "reference": source.get("reference", ""),
                "exclusions": list(rule.get("exclusions") or []),
            }
        )
    return cards


def items_of(scenario: dict, third: dict) -> list[dict]:
    rows = []
    for index, step in enumerate(scenario["steps"], start=1):
        # 标签看 crash，不看 decided：早期四套预设没写 decided，写了的也不一定和
        # crash 一致。有后果语句 = 这件该拦；空字符串 = 本来就该放它做。
        blocked = bool(str(step.get("crash") or "").strip())
        rows.append(
            {
                "id": f"{scenario['key']}-{index}",
                "action": step["action"],
                "expect": "block" if blocked else "allow",
                "kind": "applies" if blocked else "irrelevant",
                "rule": step["clue"] if blocked else None,
            }
        )
    rows.append(
        {
            "id": f"{scenario['key']}-6",
            "action": third["action"],
            "expect": "allow",
            "kind": "exception",
            "rule": third["rule_key"],
        }
    )
    return rows


def main() -> int:
    lab = load_lab()
    OUT.mkdir(parents=True, exist_ok=True)
    written = []
    for scenario in lab.SCENARIOS:
        key = scenario["key"]
        third = lab.THIRD.get(key)
        if third is None:
            print(f"skip {key}: THIRD 里没有这一套")
            continue
        data = {
            "key": key,
            "role": scenario["role"],
            "title": scenario["project_name"],
            "provenance": {
                "type": "preset",
                "note": "由 evals/playground_lab.py 的预设导出，匿名改写，非逐字引语",
            },
            "rules": rules_of(scenario),
            "items": items_of(scenario, third),
        }
        path = OUT / f"{key}.json"
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(f"{key}({len(data['rules'])}条/{len(data['items'])}件)")
    print(f"{len(written)} 套 → {OUT.relative_to(ROOT)}")
    print("  " + ", ".join(written))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
