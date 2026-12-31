"""`brief` 会把「被纠正过」的判断排到前面——那就在条目上说清它有前科。

实测（0.7.37，真库）：项目里有两条同主题判断
「导出一次性全量，不分页」与「导出按 500 条分页」，`brief --query 导出` 原本按 id
排序；给前者记一条 corrected 的应用结果之后，前者跳到了第一位，而输出里一个字
都没提它被纠正过。读的人按顺序取第一条，照着做的正好是已经被否掉的口径。

`references/efficiency.md` 写的是「给曾被纠正的判断有限优先级」——提升关注度是对的，
但关注度不该表现为「排第一且不说为什么」。这里把那件事写进条目：`corrected_times`
只在 >0 时出现，零次的判断输出与以前完全一致（不占常见路径的预算）。
"""

from __future__ import annotations

import tempfile
from pathlib import Path
import sys
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import intent  # noqa: E402


def rule(statement: str, quote: str) -> dict:
    return {
        "kind": "project-decision",
        "scope": "project",
        "project_id": "shop",
        "status": "active",
        "statement": statement,
        "reason": "本人定的口径",
        "conditions": ["导出报表"],
        "exclusions": ["只导一页时"],
        "source": {
            "type": "explicit_user",
            "reference": "2026-12-31 本机对话",
            "quote": quote,
        },
    }


def application(affected: list[str], feedback: list[str]) -> dict:
    return {
        "kind": "application",
        "scope": "project",
        "project_id": "shop",
        "status": "candidate",
        "statement": "导出全量在实际数据量下超时，改用 500 条一批",
        "reason": "实测 120 万行导出超时",
        "conditions": ["导出报表"],
        "exclusions": ["小表导出"],
        "source": {
            "type": "observed",
            "reference": "2026-12-31 导出压测",
            "quote": "120 万行导出超时，改 500 条一批才通",
        },
        "decision_effect": "把导出口径从全量改成 500 条一批",
        "outcome": "corrected",
        "user_correction": "accepted",
        "assessment": {
            "result": "corrected",
            "failure_stage": "scope",
            "retrieved_rule_ids": affected,
            "used_rule_ids": affected[:1],
            "affected_rule_ids": affected,
            "feedback_event_ids": feedback,
            "evidence": ["压测日志：超时 3 次"],
            "context_chars": 800,
            "rework_minutes": 40,
        },
    }


class BriefCorrectedHintTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        intent.initialize(self.root)
        intent.set_authorization(self.root, "synthetic", "导出就整份给")
        intent.register_project(
            self.root,
            type(
                "Args",
                (),
                {
                    "id": "shop",
                    "name": "shop",
                    "intent": "订单后台",
                    "workspace": [str(self.root)],
                    "expected_revision": None,
                },
            )(),
        )
        self.full = intent.learn(
            self.root, rule("导出一次性全量，不分页", "导出就整份给，别分页"), 1
        )
        self.paged = intent.learn(
            self.root, rule("导出按 500 条分页", "导出分页，500 条一批"), 2
        )
        state = intent.load_state(self.root)
        self.assertEqual(state["revision"], 3)

    def brief(self, query: str = "导出") -> dict:
        state = intent.load_state(self.root)
        events = intent.read_events(self.root, state)
        return intent.build_brief(state, events, query, "shop", 5, 6000)

    def correct(self, affected: list[str], feedback: list[str]) -> None:
        revision = intent.load_state(self.root)["revision"]
        intent.learn(self.root, application(affected, feedback), revision)

    def card(self, out: dict, rule_id: str) -> dict:
        for item in out["rules"]:
            if item["id"] == rule_id:
                return item
        self.fail(f"{rule_id} 不在 brief 里")

    def test_untouched_rules_keep_the_old_shape(self):
        out = self.brief()
        self.assertEqual(len(out["rules"]), 2)
        for item in out["rules"]:
            self.assertNotIn("corrected_times", item)

    def test_corrected_rule_is_labelled_and_first(self):
        self.correct([self.full["event_id"]], [self.paged["event_id"]])
        out = self.brief()
        self.assertEqual(out["rules"][0]["id"], self.full["event_id"])
        self.assertEqual(self.card(out, self.full["event_id"])["corrected_times"], 1)
        self.assertNotIn("corrected_times", self.card(out, self.paged["event_id"]))

    def test_count_is_the_number_of_corrections_not_a_flag(self):
        self.correct([self.full["event_id"]], [self.paged["event_id"]])
        # 同一次任务、同一组反馈的补充归因不重复累计（见 efficiency.md），
        # 所以第二次纠正换了来源，计数才该是 2。
        second = {**application([self.full["event_id"]], [self.paged["event_id"]])}
        second["source"] = {
            "type": "observed",
            "reference": "2026-12-31 第二次导出压测",
            "quote": "加大数据量后仍然超时",
        }
        revision = intent.load_state(self.root)["revision"]
        intent.learn(self.root, second, revision)
        out = self.brief()
        self.assertEqual(self.card(out, self.full["event_id"])["corrected_times"], 2)

    def test_labelled_even_without_query(self):
        self.correct([self.full["event_id"]], [self.paged["event_id"]])
        out = self.brief("")
        self.assertEqual(self.card(out, self.full["event_id"])["corrected_times"], 1)

    def test_global_rule_is_labelled_too(self):
        global_rule = {
            "kind": "preference",
            "scope": "global",
            "status": "active",
            "statement": "列表默认 50 条一页",
            "reason": "翻页太累",
            "conditions": ["列表页"],
            "exclusions": ["导出"],
            "source": {
                "type": "explicit_user",
                "reference": "2026-12-31 本机对话",
                "quote": "列表就 50 条",
            },
        }
        revision = intent.load_state(self.root)["revision"]
        made = intent.learn(self.root, global_rule, revision)
        defect = {
            "kind": "technical-defect",
            "scope": "global",
            "status": "candidate",
            "statement": "宽屏下列表 50 条留白过多",
            "reason": "真机截图",
            "conditions": ["宽屏列表页"],
            "exclusions": ["窄屏"],
            "source": {
                "type": "observed",
                "reference": "2026-12-31 宽屏实测",
                "quote": "宽屏下一页只有半屏内容",
            },
        }
        feedback = intent.learn(self.root, defect, revision + 1)
        corrected = {
            **application([], []),
            "scope": "global",
            "project_id": None,
            "source": {
                "type": "observed",
                "reference": "2026-12-31 全局压测",
                "quote": "宽屏下列表 50 条留白太多",
            },
            "assessment": {
                **application([], [])["assessment"],
                "affected_rule_ids": [made["event_id"]],
                "feedback_event_ids": [feedback["event_id"]],
            },
        }
        intent.learn(self.root, corrected, revision + 2)
        state = intent.load_state(self.root)
        events = intent.read_events(self.root, state)
        out = intent.build_brief(state, events, "", "shop", 5, 6000)
        self.assertEqual(self.card(out, made["event_id"])["corrected_times"], 1)


if __name__ == "__main__":
    unittest.main()
