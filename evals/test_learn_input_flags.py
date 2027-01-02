"""第 124 轮：`learn` 走 --input 时，命令行上给的逐格字段不被读，得说一句。

人手的顺序是「先 `--example` 存一份、再照帮助页补参数」：JSON 写好了，命令上又
加了 `--project` / `--status candidate` / `--when`。原来 `learn` 只读 JSON，这些
一个字都不看也不说——人以为改成候选、记到了某个项目，回头 `brief` 对不上，还得
重来一遍；JSON 缺 `project_id` 时更绕：报错说「--project 没给」，而 `--project`
明明就在命令上。

改法只动说法：成功那条 stdout 一字不动、退出码不变，只在 stderr 加一行点名；
`--expected-revision` 是真读的，不进这一行（S5 对照）。JSON 缺 `project_id` 时
报错点 JSON 那一栏，并说清命令行上的 `--project` 不读。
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

FULL = {
    "kind": "project-decision",
    "scope": "project",
    "project_id": "demo-a",
    "status": "active",
    "statement": "订单列表默认每页 50 条",
    "reason": "运营按 50 条核对过导出模板",
    "conditions": ["列表页与导出一次性全量共用同一分页"],
    "exclusions": ["导出一次性全量"],
    "source": {
        "type": "explicit_user",
        "reference": "2026-12-25 的对话",
        "quote": "以后订单列表就按 50 条",
    },
}
BAD = {k: v for k, v in FULL.items() if k != "project_id"}
NOT_READ = "不读"


def run(args, home: Path, cwd: Path, extra_env: dict | None = None):
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    env.pop("INTENT_NO_TIPS", None)
    for key, value in (extra_env or {}).items():
        env[key] = value
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True, text=True, encoding="utf-8", cwd=str(cwd), env=env,
    )


class LearnInputFlagsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.other = Path(tempfile.mkdtemp())
        for args, cwd in (
            (["init"], self.work),
            (["authorize", "--source", "2026-12-25 的对话", "--quote", "以后订单列表就按 50 条"], self.work),
            (["project", "--id", "demo-a", "--name", "甲", "--intent", "甲要解决什么",
              "--workspace", str(self.work)], self.work),
            (["project", "--id", "demo-b", "--name", "乙", "--intent", "乙要解决什么",
              "--workspace", str(self.other)], self.other),
        ):
            done = run(args, self.home, cwd)
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.full = self.work / "full.json"
        self.full.write_text(json.dumps(FULL, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        self.bad = self.work / "bad.json"
        self.bad.write_text(json.dumps(BAD, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def brief_count(self, cwd: Path) -> int:
        done = run(["brief"], self.home, cwd)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return len(json.loads(done.stdout).get("rules") or [])

    def test_project_flag_beside_input_is_named(self) -> None:
        done = run(["learn", "--input", str(self.full), "--project", "demo-b"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("--project", done.stderr, "得把给了又不读的旗标念出来")
        self.assertIn(NOT_READ, done.stderr)
        self.assertIn("--input", done.stderr, "得说清这次记的是 JSON")
        # 真落进了 JSON 写的项目；命令上那个 demo-b 没生效——所以这行不是多余的话。
        self.assertEqual(self.brief_count(self.work), 1)
        self.assertEqual(self.brief_count(self.other), 0)

    def test_status_flag_beside_input_is_named(self) -> None:
        done = run(["learn", "--input", str(self.full), "--status", "candidate"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("--status", done.stderr)
        self.assertIn(NOT_READ, done.stderr)
        self.assertNotIn("candidate", done.stdout, "status 取自 JSON：还是 active")
        self.assertEqual(self.brief_count(self.work), 1, "写成候选的话这是 0 条")

    def test_when_flag_beside_input_is_named(self) -> None:
        done = run(["learn", "--input", str(self.full), "--when", "只有列表页"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("--when", done.stderr)
        shown = run(["show", "--id", json.loads(done.stdout)["event_id"]], self.home, self.work)
        self.assertEqual(shown.returncode, 0, shown.stdout + shown.stderr)
        text = shown.stdout
        self.assertNotIn("只有列表页", text, "命令上那条 --when 没被记进去")

    def test_expected_revision_is_not_listed(self) -> None:
        """这格是真读的：列进「不读」会让人以为并发写这层失效。"""
        live = json.loads(run(["brief"], self.home, self.work).stdout)["revision"]
        done = run(["learn", "--input", str(self.full), "--expected-revision", str(live)],
                   self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stderr.strip(), "", "只给真读的旗标，不该出这行")
        other = self.work / "other.json"
        other.write_text(json.dumps({**FULL, "statement": "导出默认一次全量"},
                                   ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        wrong = run(["learn", "--input", str(other), "--expected-revision", "99"],
                    self.home, self.work)
        self.assertEqual(wrong.returncode, 1, "版本号真的会被校验（同内容会被去重，换一条才算）")
        self.assertIn("99", wrong.stderr)

    def test_input_alone_says_nothing_extra(self) -> None:
        done = run(["learn", "--input", str(self.full)], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stderr.strip(), "", "没人给多余旗标就别多话")

    def test_flags_alone_say_nothing_extra(self) -> None:
        done = run(["learn", "--statement", "导出一次全量", "--reason", "运营只核对一次",
                    "--when", "只导出", "--except", "列表页", "--quote", "导出就一次全量"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stderr.strip(), "")

    def test_missing_project_id_points_at_the_json_field(self) -> None:
        """关键：命令上给了 --project，报错不许再说「--project 没给」。"""
        done = run(["learn", "--input", str(self.bad), "--project", "demo-a"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = json.loads(done.stderr.strip().splitlines()[-1])["error"]
        self.assertIn('--input 的 JSON 里 "project_id" 没给', message)
        self.assertNotIn("--project 没给", message, "他明明给了，再说没给等于没读命令")
        self.assertIn("命令行上的 --project 不读", message, "得说清该改哪一头")
        self.assertNotIn("不能当 id", message, "空着不是格式不对")

    def test_record_missing_project_id_does_not_name_a_flag(self) -> None:
        done = run(["record", "--input", str(self.bad)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        message = json.loads(done.stderr)["error"]
        self.assertIn('--input 的 JSON 里 "project_id" 没给', message)
        self.assertIn("record 的 --input 只读这份 JSON", message)
        self.assertNotIn("--project 不读", message, "record 没有那条旗标，别点它")

    def test_no_tips_still_runs_but_stays_silent(self) -> None:
        done = run(["learn", "--input", str(self.full), "--project", "demo-b"], self.home, self.work,
                   extra_env={"INTENT_NO_TIPS": "1"})
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(done.stderr.strip(), "", "这一行是提示，INTENT_NO_TIPS 管得住")
        self.assertEqual(self.brief_count(self.work), 1, "静默不等于没写进去")


if __name__ == "__main__":
    unittest.main()
