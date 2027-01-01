"""写库被拒时的话要说清：哪一边对不上、库里现在是多少、下一步敲什么。

覆盖两类人最容易被卡住的时刻：版本号对不上（revision conflict）与事件文件名
和里面的 event_id 不一致。判据沿用仓库既有规矩（见 docs/en.html「The CLI prints
these rows in Chinese」与 validate_state 里「报错必须带 id」那条注释）：第一句给
真值，后面给能直接跑的下一步，不留一句英文让人猜。
"""

from __future__ import annotations

import argparse
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "intent", SKILL_ROOT / "scripts/intent.py"
)
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


def feedback(**overrides) -> dict:
    event = {
        "kind": "preference",
        "operation": "upsert",
        "scope": "global",
        "statement": "同类问题优先复用已确认判断",
        "reason": "减少重复解释和纠正",
        "conditions": ["目标和约束相同"],
        "exclusions": ["当前要求改变"],
        "source": {
            "type": "explicit_user",
            "reference": "synthetic-fixture",
            "quote": "这种情况以后沿用，不用再问。",
        },
        "status": "active",
    }
    return {**event, **overrides}


class WriteErrorWordingTests(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="tool-test-", dir=runs)
        self.root = Path(self.temporary.name)
        intent.initialize(self.root)
        (self.root / "data/authorization.json").write_bytes(
            intent.json_bytes(
                {
                    "enabled": True,
                    "source": "synthetic-test",
                    "quote": "允许在这个测试资料库持续记录和整理。",
                }
            )
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    # ---- 版本号对不上 -------------------------------------------------

    def test_learn_conflict_shows_both_numbers_and_next_step(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.learn(self.root, feedback(), 3)
        message = str(caught.exception)
        # 两边真值都要在：只报一句 conflict，人不知道是库里变了还是自己写错了。
        self.assertIn("已经是 0", message)
        self.assertIn("带的是 3", message)
        self.assertIn("--expected-revision", message)
        # 也要说清代价：那一步没落库、原参数还能原样再敲一次。
        # learn 要新写的事件在版本检查通过后才落盘，被拒时 data/inbox 里没有东西，
        # 所以这里不该再出现「还留在 inbox 里」（#138）。
        self.assertIn("参数还在你手上", message)
        self.assertNotIn("inbox", message)

    def test_project_conflict_shows_both_numbers(self) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.register_project(
                self.root,
                argparse.Namespace(
                    id="alpha",
                    name="alpha",
                    intent="合成项目目标",
                    workspace=[],
                    expected_revision=9,
                ),
            )
        message = str(caught.exception)
        self.assertIn("已经是 0", message)
        self.assertIn("带的是 9", message)
        self.assertIn("这次 project", message)

    def test_apply_conflict_shows_both_numbers(self) -> None:
        event_id = intent.record(self.root, feedback())["event_id"]
        with self.assertRaises(ValueError) as caught:
            intent.apply(self.root, event_id, 4)
        message = str(caught.exception)
        self.assertIn("已经是 0", message)
        self.assertIn("带的是 4", message)
        self.assertIn("这次 apply", message)

    # ---- 文件名与 event_id 不一致 -------------------------------------

    def test_apply_filename_mismatch_names_both(self) -> None:
        hand_written = self.root / "data/inbox/e-aaa.json"
        hand_written.parent.mkdir(parents=True, exist_ok=True)
        hand_written.write_bytes(
            intent.json_bytes({**feedback(), "event_id": "e-bbb"})
        )
        with self.assertRaises(ValueError) as caught:
            intent.apply(self.root, "e-aaa", 0)
        message = str(caught.exception)
        self.assertIn("e-aaa.json", message)
        self.assertIn("e-bbb", message)
        # 两条改法都要给：改名、或改 JSON 里的那个字段。
        self.assertIn("把文件名改成", message)
        self.assertIn("event_id", message)

    def test_read_events_filename_mismatch_names_both(self) -> None:
        state = deepcopy(intent.load_state(self.root))
        (self.root / "data/inbox/e-ccc.json").write_bytes(
            intent.json_bytes({**feedback(), "event_id": "e-ddd"})
        )
        state["applied_events"] = ["e-ccc"]
        with self.assertRaises(ValueError) as caught:
            intent.read_events(self.root, state)
        message = str(caught.exception)
        self.assertIn("e-ccc.json", message)
        self.assertIn("e-ddd", message)

    # ---- 库里的数据自相矛盾 -------------------------------------------

    def broken_state(self) -> dict:
        """先真学会一条，再拿这份合法状态去造各种坏法。"""
        intent.learn(self.root, feedback(), 0)
        return deepcopy(intent.load_state(self.root))

    def assert_state_error(self, state: dict, *needles: str) -> None:
        with self.assertRaises(ValueError) as caught:
            intent.validate_state(state)
        message = str(caught.exception)
        for needle in needles:
            self.assertIn(needle, message)
        # 能自救的那类要带 next_step，check 会把它抽出来单独显示。
        self.assertTrue(getattr(caught.exception, "next_step", ""))

    def test_rules_not_a_list_is_named(self) -> None:
        state = self.broken_state()
        state["rules"] = "oops"
        self.assert_state_error(state, "rules 不是列表", "现在是 文本")

    def test_projects_null_is_named_with_the_right_shape(self) -> None:
        state = self.broken_state()
        state["projects"] = None
        self.assert_state_error(state, "projects", "现在是 空值", "写 {}")

    def test_revision_not_a_number_is_named(self) -> None:
        state = self.broken_state()
        state["revision"] = "2"
        self.assert_state_error(state, "revision 不是非负整数", '文本 "2"')

    def test_schema_version_mismatch_shows_both(self) -> None:
        state = self.broken_state()
        state["schema_version"] = 99
        self.assert_state_error(state, "schema_version 对不上", "数字 99", "只认 1", "没动")

    def test_duplicate_rule_id_names_the_id_and_count(self) -> None:
        state = self.broken_state()
        rule = deepcopy(state["rules"][0])
        state["rules"].append(deepcopy(rule))
        self.assert_state_error(state, "重复的 rule id", rule["id"], "2 条")

    def test_unknown_project_reference_names_both(self) -> None:
        state = self.broken_state()
        rule = state["rules"][0]
        rule["scope"] = "project"
        rule["project_id"] = "ghost"
        self.assert_state_error(state, rule["id"], "ghost", "不在 projects 里")

    def test_broken_superseded_by_names_both(self) -> None:
        state = self.broken_state()
        rule = state["rules"][0]
        rule["superseded_by"] = "e-nowhere"
        self.assert_state_error(state, rule["id"], "e-nowhere", "superseded_by")

    def test_active_rule_without_user_evidence_is_named(self) -> None:
        state = self.broken_state()
        rule = state["rules"][0]
        rule["source"] = {**rule["source"], "type": "observed"}
        self.assert_state_error(state, rule["id"], "observed", "explicit_user")

    def test_check_hands_the_chinese_error_to_the_report(self) -> None:
        """四行表里的「库」行要给同一句中文，别退回英文。"""
        report = self.root / "data/state.json"
        state = json.loads(report.read_text(encoding="utf-8"))
        state["rules"] = "oops"
        report.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        rows = intent.integration_report(self.root, self.root.as_posix())
        store_row = [row for row in rows["rows"] if row["step"] == "库"][0]
        self.assertFalse(store_row["ok"])
        self.assertIn("rules 不是列表", store_row["detail"])
        self.assertIn("state.json", store_row["next"])


if __name__ == "__main__":
    unittest.main()
