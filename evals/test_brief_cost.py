"""把 `brief_cost.py` 量到的东西钉住：全局无条件带、项目判断有上限、体量是可算的。

这里不钉具体字符数（那句话跟着卡片文案走，改文案就会动），钉的是三条行为契约：

1. 全局判断不管问什么都带——这是 `build_brief` 的既定设计，库大了它的占比就上来；
2. 项目判断受 `--limit` 限，超出的进 `deferred_count`，而不是被悄悄丢掉；
3. 一份真库上，brief 的字符数要明显小于"把整份库带理由与例外都塞进去"。

还有一条容易踩的：没有项目时（目录没登记、也没给 `--project`）只带全局判断，
一条项目判断都不带——项目之间的判断不能因为"词碰上了"就互相串。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("brief_cost", ROOT / "evals/brief_cost.py")
cost = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(cost)


def rule(rid: str, statement: str, scope: str = "project", project: str = "bench") -> dict:
    return {
        "id": rid,
        "kind": "project-decision" if scope == "project" else "preference",
        "scope": scope,
        "project_id": project if scope == "project" else None,
        "statement": statement,
        "reason": "因为这条被真事撞过一次，所以要写下来",
        "conditions": ["改到这块时"],
        "exclusions": ["只改文案时"],
        "source": {"type": "explicit_user", "reference": "bench", "quote": statement},
        "status": "active",
    }


def store(globals_: int = 3, projects_rules: int = 30) -> dict:
    rules = [rule(f"g{i}", f"全局要求 {i}：改动前先确认影响面", scope="global") for i in range(globals_)]
    rules += [rule(f"p{i}", f"订单列表第 {i} 期的分页口径按 50 条") for i in range(projects_rules)]
    return {
        "schema_version": 1,
        "revision": 1,
        "projects": {"bench": {"name": "bench", "workspaces": []}},
        "rules": rules,
        "applied_events": [],
    }


class BriefCostTest(unittest.TestCase):
    def test_globals_are_carried_whatever_the_question_is(self) -> None:
        state = store()
        result = cost.measure(state, ["重命名设置页标题", "今晚的对账要跑很久"], project_id="bench")
        for row in result["rows"]:
            self.assertEqual(row["rules"] >= 3, True, f"全局没带全：{row}")
        brief = cost.intent.build_brief(state, [], "重命名设置页标题", "bench")
        scopes = [r["scope"] for r in brief["rules"]]
        self.assertEqual(scopes.count("global"), 3, "三条全局判断都该无条件带上")

    def test_project_rules_stop_at_the_limit_and_are_counted_as_deferred(self) -> None:
        state = store(globals_=3, projects_rules=30)
        brief = cost.intent.build_brief(state, [], "订单列表分页口径", "bench", limit=5)
        project_shown = [r for r in brief["rules"] if r["scope"] != "global"]
        self.assertLessEqual(len(project_shown), 5, "项目判断超过了 --limit")
        self.assertGreater(brief["deferred_count"], 0, "没带上的项目判断要记进 deferred_count")

    def test_no_project_carries_globals_only(self) -> None:
        """目录没登记、也没给 --project 时，别把别的项目的判断串进来。"""
        state = store()
        brief = cost.intent.build_brief(state, [], "订单列表分页口径", None)
        self.assertEqual([r for r in brief["rules"] if r["scope"] != "global"], [])
        self.assertEqual(brief["deferred_count"], 0)

    def test_brief_is_smaller_than_dumping_the_store_once_it_has_to_choose(self) -> None:
        state = store(globals_=3, projects_rules=30)
        result = cost.measure(state, cost.QUERIES, project_id="bench")
        self.assertLess(result["max_chars"], result["baseline_full_chars"])
        self.assertLessEqual(result["median_rules"], 3 + 5)

    def test_median_and_max_come_from_the_rows(self) -> None:
        state = store()
        result = cost.measure(state, cost.QUERIES, project_id="bench")
        chars = [r["chars"] for r in result["rows"]]
        self.assertEqual(result["max_chars"], max(chars))
        self.assertEqual(len(result["rows"]), len(cost.QUERIES))

    def test_baselines_are_both_non_empty(self) -> None:
        state = store()
        result = cost.measure(state, cost.QUERIES[:1], project_id="bench")
        self.assertGreater(result["baseline_statements_chars"], 0)
        self.assertGreater(
            result["baseline_full_chars"], result["baseline_statements_chars"],
            "带理由与例外的基线一定要比只写 statement 长",
        )


if __name__ == "__main__":
    unittest.main()
