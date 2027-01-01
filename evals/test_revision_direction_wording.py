"""第 98 轮：版本号「给大了」时，别再回「中间有人写过」。

真命令打出来是这样（第 97 轮末尾的对照里撞到 C3）：
库 revision 0、命令带 `--expected-revision 1`，回的是

    「库的 revision 已经是 0，你这次带的是 1：中间有人写过（另一次 learn/project、
      另一个终端、或 check --repair），版本号没对上。」

可库里连第 1 版都没写过——没人抢在中间写，也没有东西要被覆盖。
顺着这句去查「谁改了我的库」是白查，真原因通常是号从另一个库/另一台机器抄来、
`--root` 指到了别的库，或者数字敲大了。`learn` / `project` / `apply` 三处共用这段，
所以三处一起错。

现在：方向分开。手上的号比库里旧（expected < current）仍说「中间有人写过」，
和原来逐字一致；号给大了（expected > current）改说「库里还没写过这一版」，并把
「这是防覆盖」换成「这不是错，也不是有人抢着写」——那时并没有要覆盖谁。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"

sys.path.insert(0, str(ROOT / "scripts"))

MISSING = "e-11111111-1111-1111-1111-111111111111"
GLOBAL_EVENT = {
    "kind": "preference",
    "operation": "upsert",
    "scope": "global",
    "statement": "日报先给数字再给方向",
    "reason": "他只扫数字块",
    "conditions": ["每次写日报时"],
    "exclusions": ["他追问细节时不受这条约束"],
    "source": {"type": "explicit_user", "reference": "2027-01-01 的对话",
               "quote": "日报只报数字块和一句方向"},
    "status": "active",
}
LEARN_SECOND = ["learn", "--scope", "global", "--kind", "preference",
                "--statement", "另一条", "--reason", "理由", "--when", "条件",
                "--except", "例外", "--quote", "原话"]
PROJECT = ["project", "--id", "demo-orders", "--name", "示例项目",
           "--intent", "验证版本号方向", "--workspace", "."]


def run(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


def error_text(done: subprocess.CompletedProcess) -> str:
    text = done.stderr.strip() or done.stdout.strip()
    return json.loads(text)["error"]


class RevisionBase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        allowed = run(
            ["authorize", "--source", "第 98 轮测试", "--quote", "库里得先有授权才能写"],
            self.home, self.work,
        )
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def learn_one(self) -> None:
        """记一条全局判断：让库的 revision 变成 1。"""
        done = run(
            ["learn", "--scope", "global", "--kind", "preference",
             "--statement", "报告先给数字再给方向", "--reason", "他只看数字块",
             "--when", "每次日报", "--except", "问细节时", "--quote", "只报数字块"],
            self.home, self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def revision(self) -> int:
        done = run(["brief"], self.home, self.work)
        return json.loads(done.stdout)["revision"]

    def record_global(self) -> str:
        """收一条待 apply 的全局事件，返回它的 event_id；不占 revision。"""
        path = self.work / "g.json"
        path.write_text(json.dumps(GLOBAL_EVENT, ensure_ascii=False), encoding="utf-8")
        done = run(["record", "--input", str(path)], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["event_id"]

    def assertBiggerRevisionSaysNoOneWrote(self, message: str) -> None:
        self.assertIn("库里还没写过这一版", message, "号给大了时要说清库里还没到这一版")
        self.assertIn("你带的号比库里新", message, "要点明方向：手上的比库里新")
        self.assertNotIn("中间有人写过", message, "没人抢在中间写，这句是假的")
        self.assertNotIn("防覆盖", message, "那时并没有东西要覆盖")
        self.assertIn("版本号没对上", message, "还是要落在同一个门槛上")
        self.assertIn("intent brief", message, "下一步仍是看最新 revision")


class BiggerRevisionTest(RevisionBase):
    def test_learn_bigger_revision_does_not_blame_a_writer(self) -> None:
        self.learn_one()
        done = run(LEARN_SECOND + ["--expected-revision", str(self.revision() + 4)],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertBiggerRevisionSaysNoOneWrote(error_text(done))

    def test_project_bigger_revision_does_not_blame_a_writer(self) -> None:
        self.learn_one()
        done = run(PROJECT + ["--expected-revision", str(self.revision() + 4)],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertBiggerRevisionSaysNoOneWrote(error_text(done))

    def test_apply_bigger_revision_keeps_inbox_sentence(self) -> None:
        """事件真在收件箱里时，「还留在 inbox 里」仍成立，只换掉「谁写过」。"""
        event_id = self.record_global()
        done = run(["apply", "--event", event_id, "--expected-revision", "1"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertBiggerRevisionSaysNoOneWrote(message)
        self.assertIn("事件还留在 inbox 里", message, "事件确实在收件箱里")
        self.assertIn("不用重敲内容", message)

    def test_apply_bigger_revision_without_event_says_both(self) -> None:
        """事件不在 + 号给大了：①② 说全，各自都不许带假话。"""
        self.learn_one()
        done = run(["apply", "--event", MISSING,
                    "--expected-revision", str(self.revision() + 8)],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertIn("收件箱里没有事件", message)
        self.assertBiggerRevisionSaysNoOneWrote(message)
        self.assertNotIn("事件还留在 inbox 里", message, "事件不在，这句是假的")
        self.assertIn("事件补齐之后再重试才作数", message)


class SmallerRevisionStillBlamesAWriterTest(RevisionBase):
    """对照：手上的号比库里旧，原来那两句必须逐字保留。"""

    def assertSmallerRevisionKept(self, message: str) -> None:
        self.assertIn("中间有人写过", message)
        self.assertIn("另一次 learn/project", message)
        self.assertIn("这是防覆盖，不是错", message)
        self.assertNotIn("库里还没写过这一版", message, "有人确实先写过，别说没写过")

    def test_learn_smaller_revision_unchanged(self) -> None:
        self.learn_one()
        done = run(LEARN_SECOND + ["--expected-revision", "0"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertSmallerRevisionKept(error_text(done))

    def test_project_smaller_revision_unchanged(self) -> None:
        self.learn_one()
        done = run(PROJECT + ["--expected-revision", "0"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertSmallerRevisionKept(error_text(done))

    def test_apply_smaller_revision_unchanged(self) -> None:
        self.learn_one()
        event_id = self.record_global()
        done = run(["apply", "--event", event_id, "--expected-revision", "0"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertSmallerRevisionKept(message)
        self.assertIn("事件还留在 inbox 里", message)
        self.assertIn("不用重敲内容", message)

    def test_apply_smaller_revision_without_event_unchanged(self) -> None:
        self.learn_one()
        done = run(["apply", "--event", MISSING, "--expected-revision", "0"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertIn("收件箱里没有事件", message)
        self.assertSmallerRevisionKept(message)
        self.assertNotIn("事件还留在 inbox 里", message, "第 97 轮修的那句不能回潮")
        self.assertIn("事件补齐之后再重试才作数", message)


if __name__ == "__main__":
    unittest.main()
