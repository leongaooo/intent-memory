"""`check --repair` 的整份写回必须握着写锁（#99 实测：并发登记的项目被静默覆盖）。

issue #99 的现场：另一个进程 `intent project` 退出码 0、读盘也能看到项目，
等 `--repair` 把 revision 补上，项目就没了，连备份里也没有——因为它写回的是
登记之前读到的那份整份状态。这里把「读状态」与「写回」之间那段时间的并发
写者复现出来，钉住三件事：写回时锁必须在手上、并发写者必须被拒且不丢数据、
拿不到锁时一个字节都不改。
"""

from __future__ import annotations

import argparse
import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "intent_repair_lock", SKILL_ROOT / "scripts/intent.py"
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


def billing() -> argparse.Namespace:
    return argparse.Namespace(
        id="billing",
        name="Billing",
        intent="Track invoices",
        workspace=[],
        expected_revision=None,
    )


class RepairWriteLockTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="repair-lock-", dir=runs)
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

    def first_rule(self) -> str:
        event_id = intent.record(self.root, feedback())["event_id"]
        intent.apply(self.root, event_id, intent.load_state(self.root)["revision"])
        return event_id

    def rewind_revision(self) -> tuple[int, int]:
        """模拟「从旧备份恢复了 state.json」：版本号落在事件历史后面一格。"""
        state = intent.load_state(self.root)
        ahead = state["revision"]
        behind = ahead - 1
        state["revision"] = behind
        (self.root / "data/state.json").write_bytes(intent.json_bytes(state))
        return behind, ahead

    def lock_path(self) -> Path:
        return self.root / "data/.write.lock"

    def test_revision_repair_writes_under_the_lock(self) -> None:
        self.first_rule()
        behind, ahead = self.rewind_revision()
        real = intent.commit_state
        held = []

        def spy(root: Path, state: dict) -> None:
            held.append((root / "data/.write.lock").exists())
            real(root, state)

        with patch.object(intent, "commit_state", spy):
            result = intent.check(self.root, repair=True)
        self.assertTrue(result["ok"])
        self.assertEqual(held, [True], "整份写回状态时必须握着写锁")
        fixed = result["revision_fixed"]
        self.assertEqual((fixed["from"], fixed["to"]), (behind, ahead))
        self.assertTrue(Path(fixed["backup"]).exists(), "原地覆盖必须先留一份原文件")
        self.assertFalse(self.lock_path().exists(), "修完必须把锁放掉")

    def test_rules_repair_writes_under_the_lock(self) -> None:
        self.first_rule()
        state = intent.load_state(self.root)
        state["rules"][0]["statement"] = "被手工改过的一句"
        (self.root / "data/state.json").write_bytes(intent.json_bytes(state))
        real = intent.commit_state
        held = []

        def spy(root: Path, current: dict) -> None:
            held.append((root / "data/.write.lock").exists())
            real(root, current)

        with patch.object(intent, "commit_state", spy):
            result = intent.check(self.root, repair=True)
        self.assertTrue(result["ok"])
        self.assertEqual(held, [True], "按重放结果换规则时也必须握着写锁")
        self.assertFalse(self.lock_path().exists())

    def test_repair_refuses_while_another_writer_holds_the_lock(self) -> None:
        self.first_rule()
        self.rewind_revision()
        state_path = self.root / "data/state.json"
        before = state_path.read_bytes()
        self.lock_path().write_text(
            "pid=99999\ntime=2026-12-30T18:00:00+08:00\n", encoding="utf-8"
        )
        try:
            with self.assertRaises(ValueError) as caught:
                intent.check(self.root, repair=True)
        finally:
            self.lock_path().unlink()
        message = str(caught.exception)
        self.assertIn("99999", message, "把占着锁的那个 pid 说出来")
        self.assertIn("2026-12-30T18:00:00+08:00", message)
        self.assertIn("等一下", message)
        self.assertIn(".write.lock", message, "要给一条真能抄的命令")
        self.assertEqual(state_path.read_bytes(), before, "拿不到锁就一个字节都不该动")
        self.assertFalse(
            (self.root / "data/backups").exists(), "拒绝时不该留下空备份"
        )

    def test_concurrent_registration_is_refused_then_lands_after_repair(self) -> None:
        self.first_rule()
        self.rewind_revision()
        real = intent.commit_state
        refused = []

        def spy(root: Path, state: dict) -> None:
            # 修复写回之前插进另一个写入者：有锁在手上，它必须拿不到锁。
            try:
                intent.register_project(root, billing())
            except ValueError as error:
                refused.append(str(error))
            real(root, state)

        with patch.object(intent, "commit_state", spy):
            result = intent.check(self.root, repair=True)
        self.assertTrue(result["ok"])
        self.assertTrue(refused, "修复写回期间并发写入者必须被拒")
        self.assertIn("Data is locked", refused[0])
        self.assertNotIn("billing", intent.load_state(self.root)["projects"])
        left = intent.register_project(self.root, billing())
        self.assertEqual(left["revision"], 2, "修复完成后登记照样能落，版本号继续往前")
        self.assertIn("billing", intent.load_state(self.root)["projects"])


if __name__ == "__main__":
    unittest.main()
