"""记一条判断被拒时，报错得说人话：说出写错的那个值、列出能填的几种、给下一步命令。

0.7.37 真跑出来是这样的：`intent learn --kind boundary …` 回
`{"error": "Unknown event kind"}`——既没说 boundary 不在名单里，也没说名单有哪六个，
更没给一条能跑的下一步。同一处还有一批同款英文（scope / 来源类型 / 状态 / withdraw …）。
"""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import intent  # noqa: E402

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"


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


class EventErrorWordingTest(unittest.TestCase):
    def message(self, **overrides) -> str:
        with self.assertRaises(ValueError) as caught:
            intent.validate_event(feedback(**overrides))
        return str(caught.exception)

    def test_unknown_kind_names_the_value_and_all_six(self) -> None:
        message = self.message(kind="boundary")
        self.assertIn("boundary", message, "把写错的那个值原样说出来")
        for kind in ("preference", "project-decision", "goal-change", "technical-defect",
                     "business-fact", "application"):
            self.assertIn(kind, message, "六种要全列出来")
        self.assertNotIn("Unknown event kind", message, "英文原句不该原样漏给人")
        self.assertIn("intent learn --example", message, "得给一条能先跑的下一步")

    def test_missing_kind_says_it_was_not_given(self) -> None:
        event = feedback()
        del event["kind"]
        with self.assertRaises(ValueError) as caught:
            intent.validate_event(event)
        self.assertIn("没给", str(caught.exception))

    def test_unknown_scope_names_the_value_and_both_scopes(self) -> None:
        message = self.message(scope="workspace")
        self.assertIn("workspace", message)
        self.assertIn("global", message)
        self.assertIn("project", message)
        self.assertNotIn("scope must be global or project", message)
        self.assertIn("--project", message, "选 project 时缺哪个 flag 要顺手说")

    def test_global_event_with_project_id_offers_the_two_ways_out(self) -> None:
        message = self.message(project_id="pilot")
        self.assertIn("pilot", message)
        self.assertIn("project", message)
        self.assertNotIn("Global event cannot carry project_id", message)

    def test_project_decision_on_global_scope_says_which_flag(self) -> None:
        message = self.message(kind="project-decision")
        self.assertIn("project-decision", message)
        self.assertIn("--project", message)
        self.assertNotIn("Project decision must stay project-scoped", message)

    def test_unknown_source_type_names_the_value_and_three_types(self) -> None:
        message = self.message(source={"type": "boss", "reference": "x", "quote": "y"})
        self.assertIn("boss", message)
        for source_type in ("explicit_user", "observed", "inferred"):
            self.assertIn(source_type, message)
        self.assertNotIn("Unknown source type", message)
        self.assertIn("--quote", message)

    def test_active_with_observed_source_says_what_to_do_instead(self) -> None:
        message = self.message(
            source={"type": "observed", "reference": "x", "quote": "y"}
        )
        self.assertIn("observed", message)
        self.assertIn("candidate", message)
        self.assertIn("explicit_user", message)
        self.assertNotIn("Observed or inferred evidence cannot become active", message)

    def test_empty_exclusions_names_the_except_flag(self) -> None:
        message = self.message(exclusions=[])
        self.assertIn("--except", message)
        self.assertNotIn("exclusions must be a non-empty list", message)

    def test_withdraw_without_user_quote_names_the_quote_flag(self) -> None:
        message = self.message(
            operation="withdraw",
            target="g-1",
            status="candidate",
            source={"type": "inferred", "reference": "x", "quote": "y"},
        )
        self.assertIn("withdraw", message)
        self.assertIn("--quote", message)
        self.assertNotIn("Withdrawal requires explicit user evidence", message)

    def test_target_without_withdraw_says_target_is_withdraw_only(self) -> None:
        message = self.message(target="g-1")
        self.assertIn("--target", message)
        self.assertIn("withdraw", message)
        self.assertNotIn("target is only for withdrawal", message)

    def test_bad_target_id_names_the_value_and_what_ids_look_like(self) -> None:
        message = self.message(
            operation="withdraw", target="G_1"
        )
        self.assertIn("G_1", message)
        self.assertIn("连字符", message)
        self.assertNotIn("Invalid target", message)

    def test_candidate_cannot_supersede_says_the_way_forward(self) -> None:
        message = self.message(supersedes="g-1", status="candidate")
        self.assertIn("candidate", message)
        self.assertIn("active", message)
        self.assertNotIn("A candidate cannot supersede an existing rule", message)

    def test_only_decision_kinds_can_retire_names_the_three(self) -> None:
        message = self.message(
            kind="technical-defect", operation="withdraw", target="g-1"
        )
        self.assertIn("technical-defect", message)
        for kind in ("preference", "project-decision", "goal-change"):
            self.assertIn(kind, message)
        self.assertNotIn("Only decision events can retire a rule", message)


class EventErrorWordingCliTest(unittest.TestCase):
    """真 CLI 那条路：`intent learn --kind` 写错时人看到的是哪一句。"""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def run_cli(self, args: list[str]) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env["INTENT_HOME"] = str(self.home)
        env["PYTHONUTF8"] = "1"
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            cwd=str(self.work),
            env=env,
        )

    def test_learn_with_wrong_kind_speaks_chinese_and_lists_the_kinds(self) -> None:
        self.run_cli(["init"])
        self.run_cli(
            ["authorize", "--source", "2026-12-30 的对话", "--quote", "先把判断记下来"]
        )
        self.run_cli(["project", "--name", "demo", "--intent", "试一条判断"])
        done = self.run_cli(
            [
                "learn",
                "--statement", "提交前先跑全量用例",
                "--reason", "红树会被下一个人当成真红",
                "--when", "准备推任何一支分支之前",
                "--except", "只改文档、不碰代码",
                "--quote", "以后提交前先跑全量用例",
                "--kind", "boundary",
            ]
        )
        text = (done.stderr or "") + (done.stdout or "")
        self.assertNotEqual(done.returncode, 0, "写错形态不该悄悄成功")
        self.assertIn("boundary", text)
        self.assertIn("preference", text)
        self.assertIn("intent learn --example", text)
        self.assertNotIn("Unknown event kind", text)
