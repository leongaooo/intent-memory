"""会话钩子贴进来的那一行，得自己说清「这条被纠正过」。

hook 与 brief 是同一份数据的两条出口：brief 走 JSON，hook 走纯文本贴进上下文。
以前 hook 只按 recorded_at 倒序排，一条刚被纠正过的口径会安安静静地混在
「当前该用的判断」里，读的人没有任何线索。这里补上标记，并且守住两件事：
没被纠正的判断输出逐字不变；统计读不出来时宁可少一个标记，也不能让整段不贴。
"""

from __future__ import annotations

import io
import json
from contextlib import redirect_stdout
import os
from pathlib import Path
import sys
import tempfile
import unittest

SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))

import intent  # noqa: E402
import hook_context  # noqa: E402


def rule(statement: str, quote: str = "就按这个来") -> dict:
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


class HookCorrectedNoteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.work = self.root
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
            self.root, rule("导出一次性全量，不分页", "导出就整份给"), 1
        )
        self.paged = intent.learn(
            self.root, rule("导出按 500 条分页", "导出分页"), 2
        )

    def hook(self, *extra: str) -> str:
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = hook_context.main(
                ["--root", str(self.root), "--cwd", str(self.work), *extra]
            )
        self.assertEqual(code, 0)
        return buffer.getvalue()

    def correct(self, affected: list[str], feedback: list[str], reference: str) -> None:
        event = {
            "kind": "application",
            "scope": "project",
            "project_id": "shop",
            "status": "candidate",
            "statement": f"导出全量在 {reference} 里超时",
            "reason": "实测超时",
            "conditions": ["导出报表"],
            "exclusions": ["小表导出"],
            "source": {
                "type": "observed",
                "reference": reference,
                "quote": "导出超时，改 500 条一批才通",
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
                "evidence": ["压测日志"],
                "context_chars": 800,
                "rework_minutes": 40,
            },
        }
        revision = intent.load_state(self.root)["revision"]
        intent.learn(self.root, event, revision)

    def test_untouched_output_is_unchanged(self) -> None:
        out = self.hook()
        self.assertIn("- 导出按 500 条分页（条件：导出报表；例外：只导一页时）", out)
        self.assertNotIn("纠正", out)

    def test_corrected_rule_carries_the_note(self) -> None:
        self.correct([self.full["event_id"]], [self.paged["event_id"]], "2026-12-31 压测")
        out = self.hook()
        line = next(
            item for item in out.splitlines() if "一次性全量" in item
        )
        self.assertIn("〔已被纠正 1 次，先核对再用〕", line)
        other = next(item for item in out.splitlines() if "500 条分页" in item)
        self.assertNotIn("纠正", other)

    def test_note_counts_corrections(self) -> None:
        self.correct([self.full["event_id"]], [self.paged["event_id"]], "2026-12-31 压测一")
        self.correct([self.full["event_id"]], [self.paged["event_id"]], "2026-12-31 压测二")
        out = self.hook()
        self.assertIn("〔已被纠正 2 次，先核对再用〕", out)

    def test_note_survives_a_long_statement(self) -> None:
        long_rule = rule("导" * 240)
        revision = intent.load_state(self.root)["revision"]
        made = intent.learn(self.root, long_rule, revision)
        self.correct(
            [made["event_id"]], [self.paged["event_id"]], "2026-12-31 超长条压测"
        )
        out = self.hook()
        line = next(item for item in out.splitlines() if item.startswith("- 导导"))
        self.assertIn("已被纠正 1 次", line)

    def test_json_carries_the_count(self) -> None:
        self.correct([self.full["event_id"]], [self.paged["event_id"]], "2026-12-31 压测")
        payload = json.loads(self.hook("--json"))
        cards = {item["id"]: item for item in payload["project_rules"]}
        self.assertEqual(cards[self.full["event_id"]]["corrected_times"], 1)
        self.assertNotIn("corrected_times", cards[self.paged["event_id"]])

    def test_broken_store_still_prints_rules(self) -> None:
        self.correct([self.full["event_id"]], [self.paged["event_id"]], "2026-12-31 压测")
        # 事件文件丢了一份：统计读不出来，但判断本身还能贴。
        victim = self.root / "data" / "inbox" / f"{self.full['event_id']}.json"
        victim.unlink()
        out = self.hook()
        self.assertIn("导出按 500 条分页", out)
        self.assertNotIn("纠正", out)


if __name__ == "__main__":
    unittest.main()
