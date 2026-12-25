"""管道里的 `intent check` 要跟人看到的结论同进退：不可用就退出码 1。

外部实测报过一次：JSON 顶层 `ok: true`、退出码 0，而 `integration.verdict`
写着不可用——脚本只看退出码就会把半装的机器当成装好了。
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


class CheckExitCodeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_uninitialized_store_still_gives_rows_and_fails(self) -> None:
        done = run(["check"], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stderr)
        payload = json.loads(done.stdout)
        self.assertFalse(payload["usable"])
        self.assertFalse(payload["ok"])
        self.assertEqual(payload["integration"]["rows"][0]["step"], "库")
        self.assertIn("intent init", payload["integration"]["rows"][0]["next"])

    def test_store_ok_but_project_missing_fails(self) -> None:
        run(["init"], self.home, self.work)
        done = run(["check"], self.home, self.work)
        self.assertEqual(done.returncode, 1, done.stderr)
        payload = json.loads(done.stdout)
        # 库自身读得通，但这套装还没通——两个字段分开说。
        self.assertTrue(payload["ok"])
        self.assertFalse(payload["usable"])
        self.assertIn("不可用", payload["integration"]["verdict"])

    def test_text_mode_agrees_with_json(self) -> None:
        run(["init"], self.home, self.work)
        done = run(["check", "--text"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("结论", done.stdout)


if __name__ == "__main__":
    unittest.main()
