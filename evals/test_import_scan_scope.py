"""`intent import scan` 也要认当前目录属于哪个项目。

实测（0.7.36，站在已登记 checkout 的仓库里跑 `intent import scan --from CLAUDE.md`，
不给 --project）：扫出 2 条候选，输出里是 `"scope": "global"`、`"project_id": null`。
照 `--out` 的提示改完 accept 再 apply，这两条就真成了全局判断——`brief` 里
所有项目都能看见「所有金额一律用整数分表示」。同一份文件加 `--project checkout`
才是预期的项目作用域。

同一个库里 `brief`/`hook`/`check` 都拿当前目录映射项目（`evals/test_brief_resolves_cwd.py`
就是为此写的），只有 `import scan` 不拿，于是扫自己仓库的规矩默认跨项目生效。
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

CLAUDE_MD = """# 结算台

- 所有金额一律用整数分表示，不要用浮点。
"""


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


class ImportScanScopeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.alpha = Path(tempfile.mkdtemp())
        self.beta = Path(tempfile.mkdtemp())
        self.loose = Path(tempfile.mkdtemp())
        for workspace, project_id in ((self.alpha, "alpha"), (self.beta, "beta")):
            (workspace / "CLAUDE.md").write_text(
                CLAUDE_MD.replace("结算台", project_id), encoding="utf-8"
            )
        (self.loose / "CLAUDE.md").write_text(CLAUDE_MD, encoding="utf-8")
        for args in (
            ["init"],
            ["authorize", "--source", "2026-12-29 的对话",
             "--quote", "以后写代码都按我登记的来判断。"],
            ["project", "--id", "alpha", "--name", "alpha", "--intent", "甲项目",
             "--workspace", str(self.alpha)],
            ["project", "--id", "beta", "--name", "beta", "--intent", "乙项目",
             "--workspace", str(self.beta)],
        ):
            done = run(args, self.home, self.alpha)
            self.assertEqual(done.returncode, 0, done.stderr)

    def scan(self, args: list[str], cwd: Path) -> dict:
        done = run(["import", "scan", *args], self.home, cwd)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_registered_directory_scans_into_its_project(self) -> None:
        # 站在已登记的仓库里扫自己的 CLAUDE.md：不该落成全局。
        result = self.scan(["--from", "CLAUDE.md"], self.alpha)
        self.assertEqual(result["scope"], "project")
        self.assertEqual(result["project_id"], "alpha")
        self.assertGreater(result["candidates_count"], 0)
        self.assertIn("项目 alpha", result["next"])

    def test_scan_follows_the_scanned_file_not_the_cwd(self) -> None:
        # 站在 alpha 里扫 beta 的文件：规矩属于 beta。
        result = self.scan(["--from", str(self.beta / "CLAUDE.md")], self.alpha)
        self.assertEqual(result["scope"], "project")
        self.assertEqual(result["project_id"], "beta")

    def test_unregistered_directory_says_it_lands_global(self) -> None:
        result = self.scan(["--from", "CLAUDE.md"], self.loose)
        self.assertEqual(result["scope"], "global")
        self.assertIsNone(result["project_id"])
        self.assertIn("全局", result["next"])

    def test_files_from_two_projects_are_refused(self) -> None:
        done = run(
            ["import", "scan",
             "--from", str(self.alpha / "CLAUDE.md"),
             "--from", str(self.beta / "CLAUDE.md")],
            self.home,
            self.alpha,
        )
        # 消息措辞两棵树不同（0.7.36 上是英文，合了 #73 之后是中文），
        # 但「拒绝猜、点出是哪几个」这条不许变，所以只钉这两个名字。
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("alpha", done.stderr)
        self.assertIn("beta", done.stderr)

    def test_explicit_project_still_wins(self) -> None:
        result = self.scan(["--from", "CLAUDE.md", "--project", "beta"], self.alpha)
        self.assertEqual(result["scope"], "project")
        self.assertEqual(result["project_id"], "beta")


if __name__ == "__main__":
    unittest.main()
