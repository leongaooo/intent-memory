"""第 96 轮：`apply --event` 指了一个收件箱里没有的 id 时，别把锅甩给「文件」「库没建」「版本」。

真命令打出来是这样（第 96 轮普查里撞到）：

- `apply --event e-1111… --expected-revision <正好>` →
  「找不到这个文件：D:\\…\\data\\inbox\\e-1111….json 确认路径写对了；库还没建的话，
  先跑一次 intent init」——人给的是 id 不是路径，库也早建好了，两句都指错地方；
- `apply --event e-1111… --expected-revision <过时>` →
  只说版本对不上，还补一句「你那一步没落库，事件还留在 inbox 里，不用重敲内容」——
  可收件箱里压根没有这个事件，这句是假的。

现在：先看这个 id 在不在收件箱里；不在就点名给的是哪个 id、还等着 apply 的有哪几个、
收一份该怎么敲。版本也过时时两件事排在一条报错里（①②），一趟改完。

第 97 轮补一句（外部复测 #134 指出）：①② 拼在一条里之后，②还带着原来那段
「这是防覆盖，不是错：你那一步没落库，事件还留在 inbox 里，不用重敲内容」——
事件压根不在收件箱时这句是假的，照它还只是把版本号改对、再撞同一道门。
现在只有事件真的在收件箱里才保留这句；不在时②改说「事件补齐之后再重试才作数」，
下一步也指回①。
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


class ApplyBase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        allowed = run(
            ["authorize", "--source", "第 96 轮测试", "--quote", "库里得先有授权才能写"],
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
        """收一条待 apply 的全局事件，返回它的 event_id。"""
        path = self.work / "g.json"
        path.write_text(json.dumps(GLOBAL_EVENT, ensure_ascii=False), encoding="utf-8")
        done = run(["record", "--input", str(path)], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)["event_id"]


class MissingEventTest(ApplyBase):
    def test_unknown_id_says_inbox_not_file(self) -> None:
        """id 不在收件箱：说收件箱里没有，别再说「找不到这个文件」「先 intent init」。"""
        self.learn_one()
        done = run(["apply", "--event", MISSING, "--expected-revision", str(self.revision())],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertIn("收件箱里没有事件", message)
        self.assertIn(MISSING, message, "要点名他给的是哪个 id")
        self.assertNotIn("找不到这个文件", message, "他给的是 id，不是路径")
        self.assertNotIn("先跑一次 intent init", message, "库已经有了，别指回去建库")
        self.assertNotIn("data/inbox", message, "别把库内布局印给人")
        self.assertIn("intent record --input", message, "给一条能走下去的路")

    def test_unknown_id_lists_what_is_pending(self) -> None:
        """收件箱里有待 apply 的：把现有 id 点出来，省得人去抄。"""
        self.learn_one()
        event_id = self.record_global()
        done = run(["apply", "--event", MISSING, "--expected-revision", str(self.revision())],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertIn(event_id, message, "现成的那个 id 要点名")

    def test_applied_ids_are_not_advertised(self) -> None:
        """已应用过的不算「还等着 apply」：不然人拿它再 apply 一遍只换来 already_applied。"""
        self.learn_one()
        done = run(["brief"], self.home, self.work)
        state_text = (self.home / "data" / "state.json").read_text(encoding="utf-8")
        applied = json.loads(state_text)["applied_events"]
        self.assertTrue(applied, "先得真应用过一条")
        applied_id = applied[0]
        wrong = run(["apply", "--event", MISSING, "--expected-revision", str(self.revision())],
                    self.home, self.work)
        self.assertEqual(wrong.returncode, 1)
        message = error_text(wrong)
        self.assertNotIn(applied_id, message, "应用过的不该出现在「还没 apply」里")
        self.assertIn("没有等着 apply 的事件", message)
        self.assertEqual(done.returncode, 0)

    def test_missing_plus_stale_revision_says_both(self) -> None:
        """id 不在 + 版本过时：两件事一条报错说完，别让他改对 id 再撞一次版本。"""
        self.learn_one()
        done = run(["apply", "--event", MISSING, "--expected-revision", "0"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertIn("一次说全", message)
        self.assertIn("①", message)
        self.assertIn("②", message)
        self.assertIn("收件箱里没有事件", message)
        self.assertIn("revision", message)
        self.assertLess(message.index("收件箱里没有事件"), message.index("revision"),
                        "先说他给错了 id，再说版本")

    def test_missing_plus_stale_revision_drops_the_inbox_claim(self) -> None:
        """#134：事件压根不在收件箱时，②不能再说「事件还留在 inbox 里，不用重敲内容」。"""
        self.learn_one()
        done = run(["apply", "--event", MISSING, "--expected-revision", "0"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertNotIn("事件还留在 inbox 里", message, "收件箱里没有这个事件，这句是假的")
        self.assertNotIn("不用重敲内容", message)
        self.assertIn("事件补齐之后再重试才作数", message, "改说真话：先补齐再谈重试")
        self.assertIn("先按①", message, "②的下一步要指回①，别让他只改版本号")


class UnchangedPathsTest(ApplyBase):
    def test_existing_event_with_stale_revision_keeps_revision_sentence(self) -> None:
        """事件真在收件箱里时，仍只讲版本，那句「事件还留在 inbox 里」要留着。"""
        self.learn_one()
        event_id = self.record_global()
        done = run(["apply", "--event", event_id, "--expected-revision", "0"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertNotIn("收件箱里没有事件", message)
        self.assertIn("revision", message)
        self.assertIn("事件还留在 inbox 里", message,
                      "事件真在收件箱时，这句是真的，删掉会丢一条有用信息")

    def test_path_as_event_id_keeps_its_own_sentence(self) -> None:
        """`--event` 收到路径仍说「该填 id，不是文件路径」，别串成收件箱没有。"""
        self.learn_one()
        done = run(["apply", "--event", str(self.work), "--expected-revision", "0"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertIn("该填 id，不是文件路径", message)
        self.assertNotIn("收件箱里没有事件", message)

    def test_valid_event_still_applies_then_says_already_applied(self) -> None:
        """正常那条路没被动过：第一枪落库，第二枪 already_applied。"""
        self.learn_one()
        event_id = self.record_global()
        first = run(["apply", "--event", event_id, "--expected-revision", str(self.revision())],
                    self.home, self.work)
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertFalse(json.loads(first.stdout)["already_applied"])
        second = run(["apply", "--event", event_id, "--expected-revision", str(self.revision())],
                     self.home, self.work)
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertTrue(json.loads(second.stdout)["already_applied"])

    def test_learn_numbered_layout_survives_the_shared_helper(self) -> None:
        """`learn` 的 ①②③ 排版换成共用函数后，顺序与「一次说全」都得还在。"""
        done = run(["learn", "--kind", "随便写的种类", "--statement", "一句话"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = error_text(done)
        self.assertIn("一次说全", message)
        self.assertIn("①这个 kind 不认识", message)
        self.assertIn("②缺这些字段", message)
        self.assertIn("③库里还没有项目", message)


if __name__ == "__main__":
    unittest.main()
