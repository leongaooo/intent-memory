"""外部 issue #138：`learn` / `project` 因版本号被拒时，别说「事件还留在 inbox 里」。

真命令打出来是这样（main `824c708` 的空库、字段填满）：

    project --expected-revision 999  →  退出 1，「事件还留在 inbox 里，不用重敲内容」
    learn   --expected-revision 999  →  同上，且 data/inbox 里 0 个文件

这两条命令本来就不碰收件箱：`project` 只写项目状态，`learn` 要新写的事件是在版本
检查通过之后才落进 inbox 的。所以照着那句「不用重敲内容」丢掉原参数，库和收件箱里
都翻不回来——比不给提示更坏。

#135 修的是 `apply`（事件真不在收件箱时改说「事件补齐之后再重试」），但 `apply` 的前提
是先 `record`；`learn` / `project` 没有这个前提，所以那一句在这儿同样不成立。

现在三态：事件在收件箱（apply 有、learn 命中已有事件）说「还留在 inbox 里」；事件该
补齐（apply 缺事件）说「补齐之后再重试」；压根不碰收件箱（project、learn 要新写事件）
说「参数还在你手上，核对最新 revision 之后原样再敲一次」。
"""

from __future__ import annotations

import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_revision_direction_wording import (  # noqa: E402
    LEARN_SECOND,
    PROJECT,
    RevisionBase,
    error_text,
    run,
)


class NoInboxSentenceTest(RevisionBase):
    def assertNoInboxClaim(self, message: str) -> None:
        self.assertNotIn(
            "事件还留在 inbox 里", message,
            "这两条命令不碰收件箱，收件箱里也没有东西",
        )
        self.assertNotIn(
            "事件补齐之后再重试", message,
            "learn/project 本来就不要求先 record，谈不上补齐",
        )
        self.assertIn("参数还在你手上", message, "该说的是原参数还能原样再敲一次")
        self.assertIn("版本号没对上", message, "仍要落在同一个门槛上")
        self.assertIn("intent brief", message, "下一步仍是看最新 revision")

    def inbox_files(self) -> int:
        return len(list((self.home / "data" / "inbox").glob("*.json")))

    def test_project_bigger_revision_does_not_claim_inbox(self) -> None:
        done = run(PROJECT + ["--expected-revision", "999"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertNoInboxClaim(error_text(done))
        self.assertEqual(self.inbox_files(), 0, "project 不写收件箱")
        self.assertEqual(self.revision(), 0, "被拒时库不该动")

    def test_learn_bigger_revision_does_not_claim_inbox(self) -> None:
        done = run(LEARN_SECOND + ["--expected-revision", "999"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertNoInboxClaim(error_text(done))
        self.assertEqual(self.inbox_files(), 0, "新事件要过了版本检查才落盘")
        self.assertEqual(self.revision(), 0, "被拒时库不该动")

    def test_learn_stale_revision_after_a_rule_still_no_inbox_claim(self) -> None:
        """库已经写过一版、带旧版本号重来一条新判断：同样不该提收件箱。"""
        self.learn_one()
        done = run(LEARN_SECOND + ["--expected-revision", "0"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertNoInboxClaim(message)
        self.assertIn("中间有人写过", message, "手上的号比库里旧，这句成立")
        self.assertEqual(self.revision(), 1)

    def test_learn_matching_an_existing_event_keeps_the_inbox_sentence(self) -> None:
        """命中收件箱里已有的事件时，「还留在 inbox 里」是真的，别一刀切掉。"""
        event_id = self.record_global()
        self.assertEqual(self.inbox_files(), 1)
        done = run(
            ["learn", "--input", str(self.work / "g.json"),
             "--expected-revision", "1"],
            self.home, self.work,
        )
        self.assertEqual(done.returncode, 1, done.stdout)
        message = error_text(done)
        self.assertIn("事件还留在 inbox 里", message, "这条事件确实还在收件箱里")
        self.assertEqual(
            sorted(p.stem for p in (self.home / "data" / "inbox").glob("*.json")),
            [event_id],
            "被拒时收件箱不该变",
        )

    def test_apply_missing_event_still_asks_to_fill_it_in(self) -> None:
        """`apply` 缺事件那一路保持原样，别被这次改动带偏。"""
        self.learn_one()
        done = run(
            ["apply", "--event", "e-22222222-2222-2222-2222-222222222222",
             "--expected-revision", "999"],
            self.home, self.work,
        )
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertNotIn("事件还留在 inbox 里", message, "#134 已修掉的假话不该回来")
        self.assertIn("事件补齐之后再重试", message, "apply 的前提是先 record，这句成立")


if __name__ == "__main__":
    unittest.main()
