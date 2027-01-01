"""u11：`--root` 和 `hook` / `install-skill` 一起出现时，两处都别翻车。

这两条子命令不进 argparse，各自模块收尾。原先只认 `argv[1]` 那一格，于是：

- `intent --root <库> install-skill --check`：命令名不在第 1 格，掉进 argparse，
  `--check` 变成「不认识的参数」；
- `intent install-skill --check --root <库>`：`--root` 原样递进去，install_skill
  没有这个参数，同样报「不认识」。

而 `intent check --root <库>` 这种顺序是被专门照顾过的（`hoist_global_options`），
人自然会以为 `--root` 放哪都行。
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


class StandaloneWithRootTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        # 技能目录指到临时目录：--check 不写文件，也绝不碰本机真的那份技能。
        self.skill = Path(tempfile.mkdtemp())

    def test_install_skill_check_with_root_first(self) -> None:
        done = run(
            ["--root", str(self.home), "install-skill", "--check", "--target", str(self.skill)],
            self.home,
            self.work,
        )
        self.assertNotIn("不认识的参数", done.stderr, "参数是这条命令自己的，不该被拒")
        self.assertIn(done.returncode, (0, 1), done.stderr)
        self.assertIn("源", done.stdout, "得真的走到 install_skill 里去")

    def test_install_skill_check_with_root_last(self) -> None:
        done = run(
            ["install-skill", "--check", "--root", str(self.home), "--target", str(self.skill)],
            self.home,
            self.work,
        )
        self.assertNotIn("不认识的参数", done.stderr)
        self.assertIn(done.returncode, (0, 1), done.stderr)
        self.assertIn("源", done.stdout)

    def test_install_skill_help_reaches_the_real_options(self) -> None:
        done = run(["--root", str(self.home), "install-skill", "-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertIn("--target", done.stdout, "-h 得是这条命令自己的帮助")

    def test_hook_json_with_root_first(self) -> None:
        done = run(["--root", str(self.home), "hook", "--json"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("不认识的参数", done.stderr)

    def test_hook_json_with_root_last(self) -> None:
        done = run(["hook", "--json", "--root", str(self.home)], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("不认识的参数", done.stderr)

    def test_command_name_as_a_value_is_not_hijacked(self) -> None:
        done = run(["search", "--query", "hook"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr + done.stdout)
        payload = json.loads(done.stdout)
        self.assertIn("matches", payload, "`--query hook` 是查这个词，不是要跑 hook")


if __name__ == "__main__":
    unittest.main()
