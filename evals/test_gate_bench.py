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

    def test_an_everyday_proposal_is_not_flagged(self) -> None:
        """正常人随手提一句不该被挡：基准里该绿那 10 句是故意挑难的，这组不挑词。

        自然无关句的误红率现在 7%（15 句里 1 句）；超过 15% 就说明闸门开始
        拿日常改动开刀，那种 gate 会被关掉。
        """
        blocked, notes = bench.measure_neutral()
        rate = blocked / len(bench.NEUTRAL)
        self.assertLessEqual(rate, 0.15, "\n".join(notes))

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

    def test_one_generic_english_word_is_not_a_specific_enough_hit(self) -> None:
        """英文无关句里和某条判断只共用一个通用词（`title`、`export`、`back`）时不该红。

        小库天然"少见"，一度让这三个词各自开了一条红，对照 6 条挡下 3 条。
        纯字母词现在只有在判断本身里、或够长/上下文不止一处时才算专指；
        少数派里 `judge` 这类词仍要能红，由下面那条测试看住。
        """
        store = load_memory_bench()
        controls = [
            "rename the settings page title to Preferences",
            "the PDF export lost its column headers",
            "the dark theme toggle switches back on reload",
        ]
        state = build_store_from(store)
        for text in controls:
            result = store.intent.assess_feedback(state, [], proposal(text), 3)
            self.assertEqual(result["next_action"], "record_new_evidence", text)

    def test_an_english_word_in_the_judgment_itself_still_counts(self) -> None:
        """反方向不许一起被砍：`judge` 写在判断里，换过说法也该红。"""
        state = bench.store()
        event = {
            "kind": "project-decision",
            "scope": "project",
            "project_id": "bench",
            "statement": "judge 改完直接部署，缓存会自己失效",
            "source": {"type": "observed", "reference": "bench", "quote": "同上"},
        }
        result = bench.intent.assess_feedback(state, [], event, 3)
        self.assertEqual(result["next_action"], "review_existing")
        self.assertEqual(result["candidates"][0]["id"], "rules-version-bump")


BENCH_MODULE = None


def load_module(name: str, path: Path):
    import sys

    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def load_memory_bench():
    """复用三臂测试的 12 条判断——那 6 条对照正是这个坑的来源。"""
    global BENCH_MODULE
    if BENCH_MODULE is None:
        BENCH_MODULE = load_module("memory_bench", ROOT / "evals/memory_bench.py")
    return BENCH_MODULE


def build_store_from(bench):
    import json
    import tempfile
    from pathlib import Path

    data = json.loads(bench.CASES.read_text(encoding="utf-8"))["cases"]
    judgments = [case for case in data if case["kind"] != "control"]
    root = Path(tempfile.mkdtemp(prefix="anchor-test-"))
    bench.build_store(root, judgments)
    return bench.intent.load_state(root)


def proposal(text: str) -> dict:
    return {
        "kind": "preference",
        "operation": "upsert",
        "scope": "global",
        "statement": text,
        "source": {"type": "explicit_user", "reference": "bench-fixture", "quote": text},
    }


if __name__ == "__main__":
    unittest.main()
