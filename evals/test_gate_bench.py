"""把基准数钉住：召回和误红都是量出来的，不是调参调出来的。

数在 `evals/gate_bench.py` 里，规矩来自三个真地方（demo 库、codedigger 的
AGENTS.md、本仓库 CI 与文档）。要改判定，先让这两个数不掉；掉了就说明
改的不是判定，是过拟合。

另一头还有一道闸（CI 里 `evals/verify_scenarios.py`）：11 套演示场景一步都不许
错。两边一起看——召回只看基准会诱人放宽阈值，而放宽的代价先砸在演示场景上。
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("gate_bench", ROOT / "evals/gate_bench.py")
bench = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bench)


class GateBenchTest(unittest.TestCase):
    def test_recall_and_false_red_stay_where_they_were_measured(self) -> None:
        hit, miss, false_red, true_green, notes = bench.measure()
        recall = hit / (hit + miss)
        noise = false_red / (false_red + true_green)
        detail = "\n".join(notes)
        self.assertGreaterEqual(
            recall, 0.66, f"召回掉到 {recall:.0%}——当前这版是 68%\n{detail}"
        )
        self.assertLessEqual(
            noise, 0.30, f"误红涨到 {noise:.0%}——锚点上线时是 30%\n{detail}"
        )

    def test_a_paraphrase_is_caught_by_the_shared_specifics(self) -> None:
        """整句不像、但共享 `RULES_VERSION` 的说法要红——这正是锚点存在的理由。"""
        state = bench.store()
        event = {
            "kind": "project-decision",
            "scope": "project",
            "project_id": "bench",
            "statement": "判定逻辑调了，RULES_VERSION 不改也能上",
            "source": {"type": "observed", "reference": "bench", "quote": "同上"},
        }
        result = bench.intent.assess_feedback(state, [], event, 3)
        self.assertEqual(result["next_action"], "review_existing")
        top = result["candidates"][0]
        self.assertEqual(top["id"], "rules-version-bump")
        # 走到这条判断是靠 `RULES_VERSION` 这个词：要么是锚点，要么是理由栏命中。
        self.assertTrue(
            "rules_version" in (top.get("anchors") or [])
            or top.get("matched_in") in {"reason", "condition", "statement"},
            top,
        )

    def test_generic_words_alone_do_not_open_red(self) -> None:
        """只说"部署""页面""测试"不该红：通用词在库里到处都是，不算专指。"""
        state = bench.store()
        event = {
            "kind": "project-decision",
            "scope": "project",
            "project_id": "bench",
            "statement": "把部署脚本里的页面路径改一下，测试也跟着调",
            "source": {"type": "observed", "reference": "bench", "quote": "同上"},
        }
        result = bench.intent.assess_feedback(state, [], event, 3)
        self.assertEqual(result["next_action"], "record_new_evidence")


if __name__ == "__main__":
    unittest.main()
