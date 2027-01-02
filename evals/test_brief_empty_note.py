"""`brief` 一条都没选出来时，屏幕上不能再只剩一份 `"rules": []`。

真 pip 实测（Windows，刚 `intent init` 完）：

    > intent brief
    {"revision":0,...,"rules":[],...}
    （stderr 一个字没有）

`brief` 是「这个目录该用的判断」，也是新库的第一次正脸。原来零条时只把空 JSON
交出去，四种完全不同的情形在屏幕上一模一样：

1. 库里确实还没有任何判断（写入默认是关的）；
2. 判断就记在别的项目下，只是这个目录没对上项目；
3. `--global` 那一格没有跨项目判断；
4. 这个项目下有判断，但这一轮 `--query` 的词没命中。

前两种最伤：新用户会以为装坏了，老用户会以为刚记的那条丢了、于是重记一遍。

这里钉住四件事：
1. 四种空法各说各的，不混成一句；
2. 出路写成能直接粘的命令；
3. stdout 仍是那份 JSON（话只走 stderr），有内容时一个字不加；
4. 目录没对上项目那句不再叠第二遍（`brief` 本来有一条 tty 提示）。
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
import intent  # noqa: E402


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


class BriefEmptyNoteTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="brief-empty-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()
        self.elsewhere = base / "别处"
        self.elsewhere.mkdir()
        self.ok(["init"])

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def ok(self, args: list[str], cwd: Path | None = None) -> dict:
        done = run(args, self.home, cwd or self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def raw(self, args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
        return run(args, self.home, cwd or self.work)

    def learn_project_rule(self, project_id: str = "demo") -> None:
        (self.work / "demo").mkdir(exist_ok=True)
        self.ok(
            ["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"]
        )
        self.ok(
            [
                "project", "--id", project_id, "--name", "演示项目",
                "--intent", "验证 brief 的空屏提示",
                "--workspace", str(self.work / "demo"),
            ]
        )
        self.ok(
            [
                "learn", "--statement", "订单列表按 50 条一页",
                "--reason", "手机上一页更多会卡", "--when", "做订单列表分页时",
                "--except", "后台导出全量", "--quote", "订单列表按 50 条一页",
                "--project", project_id, "--kind", "preference",
            ]
        )

    # --- 空法一：库里一条判断都没有 ---------------------------------

    def test_empty_store_says_library_is_empty(self) -> None:
        done = self.raw(["brief"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("一条判断都没有", done.stderr)
        self.assertIn("revision 0", done.stderr)

    def test_empty_store_offers_first_two_steps(self) -> None:
        done = self.raw(["brief"])
        for anchor in ("intent authorize", "intent learn --example", "intent demo"):
            self.assertIn(anchor, done.stderr, anchor)
        self.assertIn("不是装坏了", done.stderr)

    def test_empty_store_is_not_reported_as_project_mismatch(self) -> None:
        done = self.raw(["brief"])
        self.assertNotIn("没认出这个目录属于哪个项目", done.stderr)

    def test_empty_store_with_global_flag_says_the_same_thing(self) -> None:
        done = self.raw(["brief", "--global"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("一条判断都没有", done.stderr)
        self.assertNotIn("跨项目（scope=global）的判断", done.stderr)

    def test_empty_store_keeps_stdout_a_plain_json(self) -> None:
        done = self.raw(["brief"])
        payload = json.loads(done.stdout)
        self.assertEqual(payload["rules"], [])
        self.assertEqual(
            sorted(payload),
            [
                "budget_chars", "budget_exceeded", "collection_focus",
                "deferred_count", "needs_expansion", "project_id",
                "revision", "rules", "truncated_by",
            ],
        )
        self.assertNotIn("一条判断都没有", done.stdout)

    # --- 空法二：判断记在别的项目下 ---------------------------------

    def test_rules_in_another_project_say_so(self) -> None:
        self.learn_project_rule()
        done = self.raw(["brief"], cwd=self.elsewhere)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("没认出这个目录属于哪个项目", done.stderr)
        self.assertIn("demo（演示项目）", done.stderr)
        self.assertIn("intent brief --project", done.stderr)
        self.assertNotIn("一条判断都没有", done.stderr)

    def test_another_project_note_keeps_stdout_empty_scope(self) -> None:
        self.learn_project_rule()
        done = self.raw(["brief"], cwd=self.elsewhere)
        payload = json.loads(done.stdout)
        self.assertIsNone(payload["project_id"])
        self.assertEqual(payload["rules"], [])

    # --- 空法三：--global 那一格没有跨项目判断 -----------------------

    def test_global_flag_without_global_rules_says_so(self) -> None:
        self.learn_project_rule()
        done = self.raw(["brief", "--global"], cwd=self.elsewhere)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("没有跨项目（scope=global）的判断", done.stderr)
        self.assertNotIn("没认出这个目录属于哪个项目", done.stderr)

    # --- 空法四：项目下有判断，但这轮 --query 没命中 -----------------

    def test_query_miss_says_how_many_rules_the_project_has(self) -> None:
        self.learn_project_rule()
        done = self.raw(["brief", "--query", "数据库迁移"], cwd=self.work / "demo")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("项目 demo 下有 1 条在用判断", done.stderr)
        self.assertIn("数据库迁移", done.stderr)
        self.assertNotIn("没认出这个目录属于哪个项目", done.stderr)

    # --- 不该变的 --------------------------------------------------

    def test_hit_inside_its_project_stays_silent(self) -> None:
        self.learn_project_rule()
        done = self.raw(["brief"], cwd=self.work / "demo")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, "")
        self.assertEqual(len(json.loads(done.stdout)["rules"]), 1)

    def test_global_hit_from_outside_stays_silent(self) -> None:
        self.ok(
            ["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"]
        )
        self.ok(
            [
                "learn", "--statement", "发布前先跑全量测试",
                "--reason", "两次漏测都出在这", "--when", "准备发版时",
                "--except", "只改文档", "--quote", "发版前先跑全量",
                "--scope", "global", "--kind", "preference",
            ]
        )
        done = self.raw(["brief"], cwd=self.elsewhere)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, "")
        self.assertEqual(len(json.loads(done.stdout)["rules"]), 1)

    # --- 空法五：记过了，但停在候选 ---------------------------------
    #
    # 候选（import scan / apply 进去的，或来源不是本人原话只能先记 candidate 的）
    # 不进 brief。原来这一格只说「库里一条判断都没有、先 authorize」：那条判断明明
    # 已经记过，授权也早开着，照着做等于把同一件事再写一遍。

    def register_demo(self, workspace: Path | None = None) -> None:
        target = workspace or (self.work / "demo")
        target.mkdir(exist_ok=True)
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"])
        self.ok(
            [
                "project", "--id", "demo", "--name", "演示项目",
                "--intent", "验证 brief 的空屏提示",
                "--workspace", str(target),
            ]
        )

    def learn_candidate(self, scope: str = "project") -> dict:
        args = [
            "learn", "--statement", "订单列表按 50 条一页",
            "--reason", "手机上一页更多会卡", "--when", "做订单列表分页时",
            "--except", "后台导出全量", "--quote", "先按 50 条存着",
            "--status", "candidate", "--kind", "preference",
        ]
        args += ["--scope", "global"] if scope == "global" else ["--project", "demo"]
        return self.ok(args)

    def test_candidate_only_library_says_it_is_pending(self) -> None:
        self.register_demo()
        self.learn_candidate()
        done = self.raw(["brief"], cwd=self.work / "demo")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("停在候选", done.stderr)
        self.assertIn("候选不进 brief", done.stderr)
        self.assertNotIn("一条判断都没有", done.stderr)

    def test_candidate_note_gives_commands_that_really_work(self) -> None:
        self.register_demo()
        self.learn_candidate()
        done = self.raw(["brief"], cwd=self.work / "demo")
        for anchor in ("intent show --id", "intent learn --status active", "candidate_hint"):
            self.assertIn(anchor, done.stderr, anchor)
        # 已经授权过了，别再教一遍 authorize / learn --example
        self.assertNotIn("intent authorize", done.stderr)
        self.assertNotIn("intent learn --example", done.stderr)

    def test_candidate_note_counts_only_what_this_directory_can_see(self) -> None:
        self.register_demo()
        self.learn_candidate()
        done = self.raw(["brief"], cwd=self.work / "demo")
        self.assertIn("1 条判断停在候选", done.stderr)
        self.assertIn("revision 2", done.stderr)

    def test_candidate_note_keeps_stdout_a_plain_json(self) -> None:
        self.register_demo()
        self.learn_candidate()
        done = self.raw(["brief"], cwd=self.work / "demo")
        payload = json.loads(done.stdout)
        self.assertEqual(payload["rules"], [])
        self.assertEqual((payload.get("candidate_hint") or {}).get("count"), 1)
        self.assertNotIn("停在候选", done.stdout)

    def test_confirming_the_candidate_fills_the_screen(self) -> None:
        """提示里那条路自己先走一遍：重记成 active 之后，这一屏就不空了。"""
        self.register_demo()
        self.learn_candidate()
        self.ok(
            [
                "learn", "--statement", "订单列表按 50 条一页",
                "--reason", "本人确认过", "--when", "做订单列表分页时",
                "--except", "后台导出全量", "--quote", "就按 50 条一页",
                "--status", "active", "--project", "demo", "--kind", "preference",
            ]
        )
        done = self.raw(["brief"], cwd=self.work / "demo")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, "")
        self.assertEqual(len(json.loads(done.stdout)["rules"]), 1)

    def test_global_candidate_from_unregistered_directory_says_pending(self) -> None:
        self.register_demo()
        self.learn_candidate(scope="global")
        done = self.raw(["brief"], cwd=self.elsewhere)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("停在候选", done.stderr)
        self.assertNotIn("没认出这个目录属于哪个项目", done.stderr)

    def test_empty_store_still_says_the_library_is_empty(self) -> None:
        """没候选时那句老话不能跟着变（对照）。"""
        done = self.raw(["brief"])
        self.assertIn("一条判断都没有", done.stderr)
        self.assertNotIn("停在候选", done.stderr)

    # --- 纯函数 ----------------------------------------------------

    def test_helper_is_silent_when_something_was_selected(self) -> None:
        state = intent.load_state(self.home)
        self.assertEqual(
            intent.brief_empty_note(state, None, False, "", [{"id": "x"}]), ""
        )

    def test_helper_returns_strings_not_none(self) -> None:
        state = intent.load_state(self.home)
        for cwd_args in ((None, False), (None, True), ("demo", False)):
            project_id, only_global = cwd_args
            note = intent.brief_empty_note(state, project_id, only_global, "", [])
            self.assertIsInstance(note, str)
            self.assertNotEqual(note, "")


if __name__ == "__main__":
    unittest.main()
