"""空库第一次上手：check 报"钩子"那一行时，给出来的必须是一条能粘就跑的命令。

实测走一遍 0.7.9：init → authorize → check → project → check 之后，钩子一行
只说"先登记项目并写入第一条判断"——没给命令，`learn` 又要求一份自己造不出来
的 JSON（kind / conditions / exclusions / source 一个都不能少），第一次用的人
就停在这里。这条测试把"打印出来的下一步真能跑通"钉住。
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


class FirstRulePathTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        run(["init"], self.home, self.work)
        run(
            [
                "authorize",
                "--source",
                "2026-12-25 的对话",
                "--quote",
                "以后订单列表就按 50 条",
            ],
            self.home,
            self.work,
        )
        run(
            [
                "project",
                "--name",
                self.work.name,
                "--id",
                "first-rule",
                "--intent",
                "这个仓库在做什么",
                "--workspace",
                str(self.work),
            ],
            self.home,
            self.work,
        )

    def hook_row(self) -> dict:
        payload = json.loads(run(["check"], self.home, self.work).stdout)
        for row in payload["integration"]["rows"]:
            if row["step"] == "钩子":
                return row
        self.fail("check 没给钩子那一行")

    def test_hook_row_points_at_a_runnable_example(self) -> None:
        row = self.hook_row()
        self.assertFalse(row["ok"])
        # 命令本身要能抽出来跑，别只给一句人话。
        self.assertIn("learn --example", row["next"])
        self.assertIn("--expected-revision", row["next"])

    def test_example_output_is_accepted_and_leaves_store_usable(self) -> None:
        helper = {"INTENT_HOME": str(self.home), "PYTHONUTF8": "1"}
        example = subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), "learn", "--example"],
            capture_output=True,
            text=True,
            cwd=str(self.work),
            env={**os.environ, **helper},
        )
        self.assertEqual(example.returncode, 0, example.stderr)
        template = json.loads(example.stdout)
        # 模板里项目名要按已登记的项目填好，别留占位符让人猜。
        self.assertEqual(template["project_id"], "first-rule")

        target = self.work / "first-rule.json"
        target.write_text(example.stdout, encoding="utf-8")
        revision = json.loads(run(["check"], self.home, self.work).stdout)["revision"]
        learned = run(
            ["learn", "--input", str(target), "--expected-revision", str(revision)],
            self.home,
            self.work,
        )
        self.assertEqual(learned.returncode, 0, learned.stderr)

        after = run(["check", "--text"], self.home, self.work)
        self.assertEqual(after.returncode, 0, after.stdout)
        self.assertIn("可用", after.stdout)

    def test_learn_without_input_still_explains_itself(self) -> None:
        done = run(["learn"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--example", done.stderr)


if __name__ == "__main__":
    unittest.main()
