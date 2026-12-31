"""隔离验证 import apply 的整批语义：一条填不全，整批都不该动。

原来的问题：预检只看 reason/conditions/exclusions，然后逐条 learn。批里第 2 条
status 写成「已采纳」或少了 statement 时，第 1 条已经进库、revision 已经 +1，
报错却说不出「已经进去几条」——人以为整批白跑，重跑又对不上 revision。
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


def candidate(index: int, statement: str, **overrides) -> dict:
    item = {
        "index": index,
        "statement": statement,
        "source": "AGENTS.md:8",
        "accept": True,
        "reason": "上个月照错的一版返工过一次",
        "conditions": ["改动涉及订单列表"],
        "exclusions": ["只读脚本不适用"],
    }
    item.update(overrides)
    return item


class ImportApplyBatchTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="import-batch-", dir=runs)
        self.root = Path(self.temporary.name)
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            json.dumps(
                {"enabled": True, "source": "test", "quote": "按这个来"},
                ensure_ascii=False,
            ).encode("utf-8")
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def payload(self, *items: dict, **overrides) -> dict:
        payload = {"scope": "global", "project_id": None, "candidates": list(items)}
        payload.update(overrides)
        return payload

    def assert_nothing_written(self) -> None:
        state = intent.load_state(self.root)
        self.assertEqual(state["revision"], 0)
        self.assertEqual(state["rules"], [])
        self.assertEqual(state["applied_events"], [])

    def test_bad_status_in_second_candidate_does_not_write_the_first(self) -> None:
        payload = self.payload(
            candidate(1, "订单列表默认按 50 条一页"),
            candidate(2, "金额一律用整数分显示", status="已采纳"),
        )
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, 0)
        message = str(caught.exception)
        self.assertIn("整批没写", message)
        self.assertIn("已采纳", message)
        self.assert_nothing_written()

    def test_missing_statement_in_second_candidate_writes_nothing(self) -> None:
        payload = self.payload(
            candidate(1, "订单列表默认按 50 条一页"),
            candidate(2, ""),
        )
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, 0)
        self.assertIn("整批没写", str(caught.exception))
        self.assert_nothing_written()

    def test_blank_entry_inside_conditions_writes_nothing(self) -> None:
        payload = self.payload(
            candidate(1, "订单列表默认按 50 条一页"),
            candidate(2, "金额一律用整数分显示", conditions=["金额展示", "  "]),
        )
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, 0)
        self.assertIn("整批没写", str(caught.exception))
        self.assert_nothing_written()

    def test_one_candidate_says_every_gap_it_has_at_once(self) -> None:
        payload = self.payload(
            candidate(1, "订单列表默认按 50 条一页", reason="", conditions=[], exclusions=[])
        )
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, 0)
        message = str(caught.exception)
        # 三项缺一样就报一样，人得跑三遍才能填对。
        self.assertIn("reason 是空的", message)
        self.assertIn("conditions 是空列表", message)
        self.assertIn("exclusions 是空列表", message)
        self.assert_nothing_written()

    def test_good_batch_still_writes_every_candidate(self) -> None:
        payload = self.payload(
            candidate(1, "订单列表默认按 50 条一页"),
            candidate(2, "金额一律用整数分显示"),
            candidate(3, "不采纳的一条", accept=False),
        )
        outcome = intent.import_apply(self.root, payload, 0)
        self.assertEqual(len(outcome["imported"]), 2)
        self.assertEqual(outcome["skipped"], 1)
        self.assertEqual(outcome["revision"], 2)
        state = intent.load_state(self.root)
        self.assertEqual([rule["statement"] for rule in state["rules"]], [
            "订单列表默认按 50 条一页",
            "金额一律用整数分显示",
        ])

    def test_first_candidate_failing_on_learn_still_reports_the_original_reason(self) -> None:
        payload = self.payload(
            candidate(1, "订单列表默认按 50 条一页"),
            scope="project",
            project_id="demo",
        )
        with self.assertRaises(ValueError) as caught:
            intent.import_apply(self.root, payload, 0)
        message = str(caught.exception)
        # 一条都没进去：不该冒出「它前面的 0 条已经入库」这种半截话。
        self.assertNotIn("已经入库", message)
        self.assert_nothing_written()


if __name__ == "__main__":
    unittest.main()
