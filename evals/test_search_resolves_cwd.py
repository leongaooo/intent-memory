"""站在项目目录里 search，得搜得到这个项目自己的判断。

`brief` / `show` / `assets` 一直都按当前目录认项目，只有 `search` 落下了：它把
`--project` 直接当作用域，没给就只查跨项目那份。于是在自己刚登记、刚记下判断的
仓库里：

    $ cd 项目目录 && intent search --query 订单
    {"revision": 4, "project": null, "matches": []}

刚记的那条项目判断搜不到，人只会以为没记上，然后重记一遍。这里钉住：项目目录里
搜得到本项目的判断、搜不到别的项目的、目录外仍然只给跨项目的。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = SKILL_ROOT / "scripts" / "intent.py"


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


def payload(done: subprocess.CompletedProcess) -> dict:
    return json.loads((done.stdout or done.stderr).strip())


class SearchResolvesCwdTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = SKILL_ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="search-cwd-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "work"
        self.work.mkdir()
        self.alpha = base / "alpha"
        self.alpha.mkdir()
        self.beta = base / "beta"
        self.beta.mkdir()
        self.elsewhere = base / "elsewhere"
        self.elsewhere.mkdir()

        self.ok(["init"])
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"])
        self.ok([
            "project", "--id", "alpha", "--name", "甲项目", "--intent", "试搜索",
            "--workspace", str(self.alpha),
        ])
        self.ok([
            "project", "--id", "beta", "--name", "乙项目", "--intent", "试隔离",
            "--workspace", str(self.beta),
        ])
        self.ok([
            "learn", "--statement", "订单列表固定 50 条", "--reason", "性能",
            "--when", "改订单列表", "--except", "无", "--quote", "就按 50 条",
            "--project", "alpha", "--kind", "project-decision",
        ])
        self.ok([
            "learn", "--statement", "退款审批走二级", "--reason", "风控",
            "--when", "动退款", "--except", "无", "--quote", "二级审批",
            "--project", "beta", "--kind", "project-decision",
        ])
        self.ok([
            "learn", "--statement", "接口报错按后端返回的 msg 显示", "--reason", "不编文案",
            "--when", "前后端联调", "--except", "无", "--quote", "用后端那句",
            "--scope", "global", "--kind", "preference",
        ])

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def ok(self, args: list[str], cwd: Path | None = None) -> dict:
        done = run(args, self.home, cwd or self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return payload(done)

    def search(self, args: list[str], cwd: Path) -> dict:
        done = run(["search", *args], self.home, cwd)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return payload(done)

    def statements(self, result: dict) -> list[str]:
        return [match["rule"]["statement"] for match in result["matches"]]

    def test_project_directory_finds_its_own_project_rule(self) -> None:
        result = self.search(["--query", "订单"], self.alpha)
        self.assertEqual(result["project"]["name"], "甲项目")
        self.assertIn("订单列表固定 50 条", self.statements(result))

    def test_project_directory_does_not_leak_the_other_project(self) -> None:
        result = self.search(["--query", "审批"], self.alpha)
        self.assertEqual(result["project"]["name"], "甲项目")
        self.assertNotIn("退款审批走二级", self.statements(result))

    def test_project_directory_still_includes_global_rules(self) -> None:
        result = self.search(["--query", "报错"], self.alpha)
        self.assertEqual(result["project"]["name"], "甲项目")
        self.assertIn("接口报错按后端返回的 msg 显示", self.statements(result))

    def test_outside_any_project_only_global_rules(self) -> None:
        result = self.search(["--query", "订单"], self.elsewhere)
        self.assertIsNone(result["project"])
        self.assertEqual([], result["matches"])
        global_hit = self.search(["--query", "报错"], self.elsewhere)
        self.assertIn("接口报错按后端返回的 msg 显示", self.statements(global_hit))

    def test_explicit_project_wins_over_the_current_directory(self) -> None:
        """站在甲项目里点名乙项目，照直给乙的，不因目录对不上就报歧义。"""
        result = self.search(["--query", "退款", "--project", "beta"], self.alpha)
        self.assertEqual(result["project"]["name"], "乙项目")
        self.assertIn("退款审批走二级", self.statements(result))


if __name__ == "__main__":
    unittest.main()
