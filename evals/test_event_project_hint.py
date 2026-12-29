"""照 `templates/feedback.json` 原样跑第一次，报错要说清缺哪个项目、库里有哪些。

实测（0.7.36）：SKILL.md 让用户 `intent learn --input feedback.json`，而 templates 里
那份样例的 project_id 写的是 `example-product`；原样跑回的是一句英文
`Register the project before applying this event`——不说哪个 id、不说库里有哪些、
也不说怎么登记。第一次上手的人只会以为工具坏了。

这里钉三件事：①报错点名是哪个 id；②报错列出库里已有的项目；③SKILL.md 里明说
模板是占位、要换成自己的 id。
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
FEEDBACK = ROOT / "templates" / "feedback.json"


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


class EventProjectHintTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        (self.work / "CLAUDE.md").write_text("# 结算台\n", encoding="utf-8")
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-29 的对话",
             "--quote", "以后写代码都按我登记的来判断。"],
            ["project", "--id", "checkout", "--name", "结算台",
             "--intent", "把结算台做对", "--workspace", str(self.work)],
        ):
            got = run(args, self.home, self.work)
            self.assertEqual(got.returncode, 0, got.stderr or got.stdout)

    def test_error_names_the_missing_project_and_what_exists(self) -> None:
        # 原样跑 shipped 样例：project_id 还是 example-product
        got = run(["learn", "--input", str(FEEDBACK), "--expected-revision", "1"],
                  self.home, self.work)
        self.assertNotEqual(got.returncode, 0)
        out = got.stdout + got.stderr
        payload = json.loads(got.stdout) if got.stdout.strip().startswith("{") else {}
        message = str(payload.get("error", out))
        # 点名是哪个项目没登记
        self.assertIn("example-product", message)
        # 列出库里现有哪些项目，人照着改就行
        self.assertIn("checkout", message)
        # 给出登记这一步怎么写
        self.assertIn("intent project --id", message)

    def test_empty_store_says_so_instead_of_listing_nothing(self) -> None:
        empty = Path(tempfile.mkdtemp())
        home = Path(tempfile.mkdtemp())
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-29 的对话",
             "--quote", "以后写代码都按我登记的来判断。"],
        ):
            self.assertEqual(run(args, home, empty).returncode, 0)
        revision = json.loads(run(["brief", "--query", "x"], home, empty).stdout)["revision"]
        got = run(["learn", "--input", str(FEEDBACK), "--expected-revision", str(revision)],
                  home, empty)
        self.assertNotEqual(got.returncode, 0)
        message = str((json.loads(got.stdout) if got.stdout.strip().startswith("{") else {})
                      .get("error", got.stdout + got.stderr))
        self.assertIn("库里还没有项目", message)

    def test_swapping_the_placeholder_writes_the_event(self) -> None:
        payload = json.loads(FEEDBACK.read_text(encoding="utf-8"))
        payload["project_id"] = "checkout"
        target = Path(tempfile.mkdtemp()) / "feedback.json"
        target.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        got = run(["learn", "--input", str(target), "--expected-revision", "1"],
                  self.home, self.work)
        self.assertEqual(got.returncode, 0, got.stderr or got.stdout)
        self.assertIn("event_id", got.stdout)

    def test_skill_md_says_the_templates_are_placeholders(self) -> None:
        text = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("example-product", text)
        self.assertIn("占位", text)


if __name__ == "__main__":
    unittest.main()
