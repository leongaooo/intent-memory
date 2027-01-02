"""隔离验证「入库被拒时逐条说清缺哪一项」：空列表 ≠ 没填，批内一条坏只报那一条。

背景（真跑撞出来的，不是推想）：`intent import scan` 扫出一份候选，三条都填了
`reason` + `conditions: []` + `exclusions: []`（照字面理解「没有条件、没有例外」），
`intent import apply` 回的是一句「缺 reason / conditions / exclusions → 1, 2, 3」。
看的人第一反应是「我明明填了」，然后逐条去翻自己那份 json——而真正的原因是
**空列表不算填了**，而且三条里到底谁缺哪一项，报错一个字没说。

这组用例钉住：逐条点名、把「空列表（不是没填）」说出来、给一条能照着填的例子、
整批不写、库不动。开口径的判据不变——不代填（替人补条件等于替人做决定）。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", SKILL_ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


def complete_candidate(index: int = 1) -> dict:
    return {
        "index": index,
        "statement": "改动涉及已有数据前先备份",
        "heading": "项目规矩 > 代码",
        "source": "AGENTS.md:16",
        "duplicate_of": None,
        "accept": True,
        "reason": "上次没备份导致回滚不了，重做了三小时",
        "conditions": ["改动涉及已有数据"],
        "exclusions": ["只读脚本不适用"],
    }


class ImportApplyGapWordingTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="gap-wording-", dir=runs)
        self.root = Path(self.temporary.name) / "lib"
        self.root.mkdir()
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            json.dumps(
                {"enabled": True, "source": "test", "quote": "按这个来"},
                ensure_ascii=False,
            ).encode("utf-8")
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def payload(self, *candidates: dict) -> dict:
        return {"scope": "global", "project_id": None, "candidates": list(candidates)}

    def apply_message(self, payload: dict) -> str:
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, None)
        return str(caught.exception)

    def test_empty_conditions_is_named_as_empty_not_missing(self) -> None:
        broken = complete_candidate()
        broken["conditions"] = []
        message = self.apply_message(self.payload(broken))
        self.assertIn("conditions 是空列表（不是没填）", message)
        # 空列表和「压根没写这一栏」是两件事，报错必须把区别说出来。
        self.assertIn("适用范围", message)

    def test_empty_exclusions_is_named_with_what_to_write(self) -> None:
        broken = complete_candidate()
        broken["exclusions"] = []
        message = self.apply_message(self.payload(broken))
        self.assertIn("exclusions 是空列表（不是没填）", message)
        # 例子要写成 JSON 栏名：import apply 只有 --input / --expected-revision，
        # 照着报错去敲 --except 只会被回一句 unrecognized arguments。
        self.assertIn(
            '"exclusions": ["代码标识符、日志键名"]', message, "得给一个人能照着写的例子"
        )
        self.assertNotIn("--except", message, "import apply 没有这个旗标")

    def test_blank_reason_says_what_a_reason_is_not(self) -> None:
        broken = complete_candidate()
        broken["reason"] = "   "
        message = self.apply_message(self.payload(broken))
        self.assertIn("reason 是空的", message)
        self.assertIn("别拿结论本身当理由", message)

    def test_each_incomplete_candidate_gets_its_own_line(self) -> None:
        first = complete_candidate(1)
        first["conditions"] = []
        second = complete_candidate(2)
        second["exclusions"] = []
        message = self.apply_message(self.payload(first, second))
        self.assertIn("第 1 条", message)
        self.assertIn("第 2 条", message)
        # 第 1 条只缺 conditions，第 2 条只缺 exclusions——不能串味。
        line1 = message.split("第 1 条", 1)[1].split("第 2 条", 1)[0]
        self.assertIn("conditions", line1)
        self.assertNotIn("exclusions", line1)

    def test_complete_candidate_is_not_accused_when_a_neighbour_is_broken(self) -> None:
        good = complete_candidate(1)
        broken = complete_candidate(2)
        broken["reason"] = ""
        message = self.apply_message(self.payload(good, broken))
        self.assertIn("第 2 条", message)
        self.assertNotIn("第 1 条", message, "好的那条不该被一起点名")

    def test_same_gaps_are_explained_once_for_all_of_them(self) -> None:
        candidates = []
        for index in (1, 2, 3):
            item = complete_candidate(index)
            item["conditions"] = []
            item["exclusions"] = []
            candidates.append(item)
        message = self.apply_message(self.payload(*candidates))
        self.assertIn("第 1、2、3 条", message)
        # 三条同缺不该把同一句解释印三遍。
        self.assertEqual(message.count("conditions 是空列表"), 1)
        self.assertEqual(message.count("exclusions 是空列表"), 1)

    def test_rejected_batch_writes_nothing(self) -> None:
        broken = complete_candidate(1)
        broken["conditions"] = []
        good = complete_candidate(2)
        self.apply_message(self.payload(good, broken))
        state = intent.load_state(self.root)
        self.assertEqual(state["revision"], 0)
        self.assertEqual(state["rules"], [])

    def test_message_points_at_a_runbook_instead_of_a_dead_end(self) -> None:
        broken = complete_candidate()
        broken["conditions"] = []
        broken["exclusions"] = []
        message = self.apply_message(self.payload(broken))
        self.assertIn("intent learn --example", message)

    def test_complete_batch_still_goes_through(self) -> None:
        outcome = intent.import_apply(self.root, self.payload(complete_candidate()), 0)
        self.assertEqual(len(outcome["imported"]), 1)
        self.assertEqual(len(intent.load_state(self.root)["rules"]), 1)


class LearnFlagsGapWordingTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="gap-learn-", dir=runs)
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def flags(self, **overrides):
        import argparse

        fields = {
            "statement": "文案改动一律中文",
            "reason": "本人要求用户可见文字用中文",
            "conditions": ["所有用户可见文案"],
            "exclusions": ["代码标识符与日志键名"],
            "project": None,
            "scope": "global",
            "kind": "preference",
            "reference": "AGENTS.md:5",
            "quote": "文案改动一律中文，英文只留在代码标识符里",
            "status": "active",
            "expected_revision": None,
        }
        fields.update(overrides)
        return argparse.Namespace(**fields)

    def message(self, flags) -> str:
        with self.assertRaises(ValueError) as caught:
            intent.learn_from_flags(self.root, flags)
        return str(caught.exception)

    def test_empty_lists_are_not_treated_as_filled(self) -> None:
        message = self.message(self.flags(conditions=[], exclusions=[]))
        self.assertIn("--when", message)
        self.assertIn("--except", message)
        self.assertIn("空列表不算填了", message)

    def test_message_says_why_those_two_fields_matter(self) -> None:
        message = self.message(self.flags(conditions=[], exclusions=[]))
        self.assertIn("适用范围", message)
        self.assertIn("误用", message)

    def test_message_keeps_the_runbook_pointer(self) -> None:
        message = self.message(self.flags(conditions=[], exclusions=[]))
        self.assertIn("intent learn --example", message)

    def test_only_the_missing_field_is_named(self) -> None:
        message = self.message(self.flags(quote=""))
        self.assertIn("--quote", message)
        self.assertNotIn("--when", message)
        self.assertNotIn("--except", message)

    def test_whitespace_only_condition_counts_as_missing(self) -> None:
        message = self.message(self.flags(conditions=["   "], exclusions=["  "]))
        self.assertIn("--when", message)
        self.assertIn("--except", message)


if __name__ == "__main__":
    unittest.main()
