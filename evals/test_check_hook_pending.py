# -*- coding: utf-8 -*-
"""check 的「钩子」那一行：库里只有候选判断时，下一步不是「再写一条」。

钩子只贴 status=active 的判断（设计如此：候选等本人确认）。可前四行表把
「钩子没输出」一律写成「该目录下 intent hook 没有输出」＋「learn --example
拿模板写第一条」，于是 `import scan/apply` 进来一堆候选、或来源不是本人原话
只能先记成候选的人，看到的下一步是「再写一条」——把已经记过的话再说一遍，
而真正缺的那一步（确认那条）一个字都没提。

这里守住两端：库里一条判断都没有时仍给原来的模板命令；有候选时说清几条、
下一步是确认；候选不属于本项目时不许算进来。
"""

from __future__ import annotations

import argparse
import sys
import tempfile
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import intent  # noqa: E402


def event(
    statement: str,
    scope: str = "project",
    project_id: str | None = "demo",
    status: str = "active",
) -> dict:
    payload = {
        "kind": "project-decision" if scope == "project" else "preference",
        "operation": "upsert",
        "scope": scope,
        "statement": statement,
        "reason": "测试里造的判断，理由从简。",
        "conditions": ["同类任务"],
        "exclusions": ["条件变化时重判"],
        "source": {"type": "explicit_user", "reference": "check-hook", "quote": "就按这个来"},
        "status": status,
    }
    if scope == "project":
        payload["project_id"] = project_id
    return payload


class CheckHookPendingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.base = Path(self.temporary.name)
        self.store = self.base / "store"
        self.work = self.base / "work"
        self.store.mkdir()
        self.work.mkdir()
        intent.initialize(self.store)
        intent.set_authorization(self.store, "check-hook", "验证钩子那一行")
        intent.register_project(
            self.store,
            argparse.Namespace(
                id="demo",
                name="示例项目",
                intent="验证钩子行",
                workspace=[str(self.work)],
                expected_revision=intent.load_state(self.store)["revision"],
            ),
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def learn(self, payload: dict) -> None:
        intent.learn(self.store, payload, intent.load_state(self.store)["revision"])

    def hook_row(self) -> dict:
        report = intent.integration_report(self.store, str(self.work), dirs=[])
        for row in report["rows"]:
            if row["step"] == "钩子":
                return row
        self.fail("check 没给钩子那一行")

    def test_empty_store_keeps_the_example_command(self) -> None:
        row = self.hook_row()
        self.assertFalse(row["ok"])
        self.assertIn("该目录下 intent hook 没有输出", row["detail"])
        self.assertIn("learn --example", row["next"])
        self.assertIn("--expected-revision", row["next"])

    def test_one_candidate_points_at_confirming_instead_of_writing_again(self) -> None:
        self.learn(event("导出就整份给", status="candidate"))
        row = self.hook_row()
        self.assertFalse(row["ok"])
        self.assertIn("1 条候选判断还没确认", row["detail"])
        self.assertIn("候选和历史不进上下文", row["detail"])
        self.assertIn("--status active", row["next"])
        self.assertIn("--quote", row["next"])
        self.assertNotIn("learn --example", row["next"])

    def test_count_reflects_every_candidate_in_scope(self) -> None:
        self.learn(event("导出就整份给", status="candidate"))
        self.learn(event("报表只给汇总", status="candidate"))
        row = self.hook_row()
        self.assertIn("2 条候选判断还没确认", row["detail"])

    def test_global_candidate_counts_too(self) -> None:
        self.learn(event("回复先给结论", scope="global", project_id=None, status="candidate"))
        row = self.hook_row()
        self.assertIn("1 条候选判断还没确认", row["detail"])

    def test_candidate_of_another_project_does_not_count(self) -> None:
        intent.register_project(
            self.store,
            argparse.Namespace(
                id="other",
                name="other",
                intent="另一个项目",
                workspace=[str(self.base / "other-work")],
                expected_revision=intent.load_state(self.store)["revision"],
            ),
        )
        self.learn(event("别的项目的候选", project_id="other", status="candidate"))
        row = self.hook_row()
        self.assertIn("该目录下 intent hook 没有输出", row["detail"])
        self.assertIn("learn --example", row["next"])

    def test_active_rule_still_makes_the_row_pass(self) -> None:
        self.learn(event("导出就整份给", status="candidate"))
        self.learn(event("在用的判断", status="active"))
        row = self.hook_row()
        self.assertTrue(row["ok"])
        self.assertIn("能输出", row["detail"])

    def test_verdict_carries_the_candidate_reason(self) -> None:
        self.learn(event("导出就整份给", status="candidate"))
        report = intent.integration_report(self.store, str(self.work), dirs=[])
        self.assertIn("候选判断还没确认", report["verdict"])

    def test_printed_table_says_it_too(self) -> None:
        self.learn(event("导出就整份给", status="candidate"))
        report = intent.integration_report(self.store, str(self.work), dirs=[])
        text = intent.format_integration(report)
        self.assertIn("候选判断还没确认", text)
        self.assertIn("--status active", text)

    def test_helper_counts_only_candidates(self) -> None:
        self.learn(event("在用", status="active"))
        self.learn(event("候选", status="candidate"))
        state = intent.load_state(self.store)
        self.assertEqual(intent.pending_rules_in_scope(state, "demo"), 1)
        self.assertEqual(intent.pending_rules_in_scope(state, "nope"), 0)
        # 历史状态读得到但学不进去：手造一份把四种状态都摆上，确认只数候选。
        mixed = {
            "rules": [
                {"status": "active", "scope": "project", "project_id": "demo"},
                {"status": "candidate", "scope": "project", "project_id": "demo"},
                {"status": "superseded", "scope": "project", "project_id": "demo"},
                {"status": "withdrawn", "scope": "project", "project_id": "demo"},
                {"status": "candidate", "scope": "global"},
            ]
        }
        self.assertEqual(intent.pending_rules_in_scope(mixed, "demo"), 2)


if __name__ == "__main__":
    unittest.main()
