"""u11：只敲 `intent` 或 `intent import` 时，别回「缺必填参数：command」。

`command` / `import_command` 是 argparse 给「子命令这一格」起的内部名字，不是
一个能敲的东西。刚装完第一次敲 `intent`，看到的就是

    报错：缺必填参数：command（上面「用法」里带方括号的是可选的，其余都要给）

人看到的是「缺一个叫 command 的参数」，可它是什么、该敲什么，一个字的线索都
没有。这句该说的是「后面要跟一条子命令」，并把起步那几条点出来。
"""

from __future__ import annotations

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


class BareCommandWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_bare_root_points_at_starter_commands(self) -> None:
        done = run([], self.home, self.work)
        self.assertEqual(done.returncode, 2, "没给子命令仍是写法错，解析行为不变")
        self.assertIn("没说做什么", done.stderr)
        for name in ("init", "check", "authorize"):
            self.assertIn(f"intent {name}", done.stderr, "起步那几条得点名")
        self.assertNotIn("缺必填参数：command", done.stderr, "别把内部名字当参数名给人看")

    def test_bare_root_still_shows_usage(self) -> None:
        done = run([], self.home, self.work)
        self.assertIn("用法：intent.py", done.stderr, "用法行照旧贴着，不能只剩一句话")

    def test_bare_import_lists_its_own_subcommands(self) -> None:
        done = run(["import"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("没说做什么", done.stderr)
        for name in ("scan", "apply", "boundary"):
            self.assertIn(f"intent import {name}", done.stderr)
        self.assertNotIn("缺必填参数：import_command", done.stderr)

    def test_starter_names_exist_in_real_help(self) -> None:
        done = run(["-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        for name in ("init", "check", "authorize"):
            self.assertIn(name, done.stdout, "提示里点的名字必须是真有这条命令")
        grouping = run(["import", "-h"], self.home, self.work)
        self.assertEqual(grouping.returncode, 0)
        for name in ("scan", "apply", "boundary"):
            self.assertIn(name, grouping.stdout)

    def test_required_flag_on_leaf_command_keeps_old_wording(self) -> None:
        done = run(["show"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("缺必填参数：--id", done.stderr, "叶子命令的缺参数照旧，别被这句盖掉")
        self.assertNotIn("没说做什么", done.stderr)

    def test_subcommand_sentence_function(self) -> None:
        try:
            from argparse_zh import missing_command_sentence
        except ImportError as missing:
            self.fail(f"还没有 missing_command_sentence：{missing}")
        many = ["init", "check", "authorize", "assets", "show", "export"]
        wide = missing_command_sentence("intent", many)
        self.assertIn("intent init", wide)
        self.assertIn("一共 6 条", wide, "先报总数，再按用途铺表")
        self.assertIn("管资产：assets", wide, "分组表要按用途把这些命令归好")
        few = missing_command_sentence("intent import", ["scan", "apply", "boundary"])
        self.assertIn("intent import scan", few)
        self.assertNotIn("其余", few, "总共三条就都列出来，不用说还剩几条")


if __name__ == "__main__":
    unittest.main()
