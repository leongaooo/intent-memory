"""给已有的项目补一个目录，不该逼人把 --name / --intent 再敲一遍。

实测（真 pip 0.7.37）：跟着 `learn` 和 `brief` 自己给的补救命令走——

    intent project --id pilot --workspace D:/work/pilot

回的是 argparse 的英文：

    intent.py project: error: the following arguments are required: --name, --intent

也就是"补目录"这条路对已有项目根本不成立：要么重敲 name / intent（敲歪或漏一项，
库里就悄悄换了一份），要么没法把这个目录绑给它。而 `learn` 遇到没登记目录时给的
提示正是这个动作。这里把「新建」和「补目录 / 改名」分开：只有库里还没有这个项目时
才追问 --name 与 --intent，且用中文点名缺哪一项。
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


class ProjectBindExistingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        self.extra = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-30 的对话",
             "--quote", "试点店先跑通首单"],
            ["project", "--id", "pilot", "--name", "试点店",
             "--intent", "跑通首单", "--workspace", str(self.work)],
        ):
            done = run(args, self.home, self.work)
            self.assertEqual(done.returncode, 0, done.stderr)

    def project_state(self) -> dict:
        state = json.loads((self.home / "data" / "state.json").read_text(encoding="utf-8"))
        return state["projects"]["pilot"]

    def test_bind_extra_directory_with_only_id_and_workspace(self) -> None:
        done = run(
            ["project", "--id", "pilot", "--workspace", str(self.extra)],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload["project_id"], "pilot")
        # 只给一个 --workspace 是"改绑到这一个目录"，与既有行为一致
        self.assertEqual(payload["workspaces"], [str(self.extra)])
        self.assertIn("沿用原来的", payload["note"])
        project = self.project_state()
        # 没给的那两项不能被清空
        self.assertEqual(project["name"], "试点店")
        self.assertEqual(project["intent"], "跑通首单")
        self.assertEqual(project["workspaces"], [str(self.extra)])

    def test_rename_with_only_id_and_name_keeps_intent(self) -> None:
        done = run(
            ["project", "--id", "pilot", "--name", "试点店（改）"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        project = self.project_state()
        self.assertEqual(project["name"], "试点店（改）")
        self.assertEqual(project["intent"], "跑通首单")

    def test_new_project_without_name_names_what_is_missing(self) -> None:
        done = run(["project", "--workspace", str(self.extra)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--name", done.stderr)
        self.assertIn("--intent", done.stderr)
        # 别再回 argparse 的英文
        self.assertNotIn("the following arguments are required", done.stderr)

    def test_unknown_id_without_intent_points_at_the_register_form(self) -> None:
        done = run(
            ["project", "--id", "nobody", "--name", "没人",
             "--workspace", str(self.extra)],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("--intent", done.stderr)
        self.assertIn("nobody", done.stderr)


if __name__ == "__main__":
    unittest.main()
