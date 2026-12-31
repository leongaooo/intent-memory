"""`intent learn` 不给 --project 时，也该按当前目录认项目。

实测（真 pip 0.7.37，两个项目都登记好了）：站在 `shop` 自己的 workspace 里
跑 `intent brief` 认得出 `project_id: shop`，可同一目录里跑 `intent learn
--statement …` 回的是

    {"error": "库里有多个项目，用 --project 指定一个：other、shop"}

——brief / show / gate / hook / import scan 全都按当前目录认项目，只有写入这
头不认。反过来，库里只剩一个项目、而当前目录根本没登记给它时，learn 又会默
默记进那个项目（连回包里都不告诉人是哪条），紧接着在原地 brief 一条也看不见，
人只会以为"我记的判断丢了"。

所以写入这头改成：先按目录认（和读的那几头同一把尺子）；目录认不出来时——
多个项目就点名让人挑，只剩一个就照旧记给它，但把"记到哪了、为什么在这里看不
见"写进回包的 note。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"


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


LEARN_ARGS = [
    "learn",
    "--statement", "订单列表每页 20 条",
    "--reason", "翻页成本低",
    "--when", "后台列表默认页",
    "--except", "移动端一次只给 8 条",
    "--quote", "后台列表一页 20 条就够了",
]


class LearnResolvesCwdTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.other = Path(tempfile.mkdtemp())
        self.loose = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-30 的对话",
             "--quote", "以后后台列表一页 20 条"],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stderr)

    def register(self, project_id: str, workspace: Path) -> None:
        done = run(
            ["project", "--id", project_id, "--name", project_id,
             "--intent", "订单后台", "--workspace", str(workspace)],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)

    def two_projects(self) -> None:
        self.register("shop", self.work)
        self.register("other", self.other)

    def test_learn_in_the_projects_own_directory_lands_in_that_project(self) -> None:
        self.two_projects()
        done = run(LEARN_ARGS, self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload["project_id"], "shop")
        # 同一个目录里紧接着 brief 要能看见它，否则写和读还是两套口径。
        brief = run(["brief"], self.home, self.work)
        self.assertEqual(brief.returncode, 0, brief.stderr)
        briefed = json.loads(brief.stdout)
        self.assertEqual(briefed["project_id"], "shop")
        self.assertEqual(
            [rule["statement"] for rule in briefed["rules"]],
            ["订单列表每页 20 条"],
        )

    def test_unbound_directory_still_asks_which_project_with_multiple(self) -> None:
        self.two_projects()
        done = run(LEARN_ARGS, self.home, self.loose)
        self.assertEqual(done.returncode, 1)
        self.assertIn("shop", done.stderr)
        self.assertIn("other", done.stderr)
        self.assertIn("--project", done.stderr)
        # 被拒的时候别留半条。
        brief = run(["brief", "--project", "shop"], self.home, self.work)
        self.assertEqual(json.loads(brief.stdout)["rules"], [])

    def test_unbound_directory_with_one_project_says_where_it_went(self) -> None:
        self.register("shop", self.work)
        done = run(LEARN_ARGS, self.home, self.loose)
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload["project_id"], "shop")
        note = payload.get("note", "")
        self.assertIn("没登记给任何项目", note)
        self.assertIn("--project shop", note)
        # note 说的就是这件事：站在原地读不到它。
        brief = run(["brief"], self.home, self.loose)
        self.assertEqual(json.loads(brief.stdout)["project_id"], None)
        self.assertEqual(json.loads(brief.stdout)["rules"], [])

    def test_explicit_project_still_wins_over_the_directory(self) -> None:
        self.two_projects()
        done = run(LEARN_ARGS + ["--project", "other"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["project_id"], "other")
        shown = run(["brief", "--project", "other"], self.home, self.work)
        self.assertEqual(
            [rule["statement"] for rule in json.loads(shown.stdout)["rules"]],
            ["订单列表每页 20 条"],
        )
        self.assertEqual(
            json.loads(run(["brief"], self.home, self.work).stdout)["rules"], []
        )

    def test_ambiguous_directory_refuses_to_guess(self) -> None:
        self.register("shop", self.work)
        self.register("copy", self.work)
        done = run(LEARN_ARGS, self.home, self.work)
        self.assertEqual(done.returncode, 1)
        # 认目录这层点名了同时命中的两个项目；learn 再补一句该记给谁
        self.assertIn("shop", done.stderr)
        self.assertIn("copy", done.stderr)
        self.assertIn("--project", done.stderr)


if __name__ == "__main__":
    unittest.main()
