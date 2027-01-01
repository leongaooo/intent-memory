"""u10：报错时印的「用法」得是这条命令的，不是整棵树的。

「不认识的参数」由顶层解析器发出（子命令自己看不到多出来的词），可人敲的是
`intent record --event x.json`。照顶层印，上面贴的是 26 条子命令的名字，而下面
那句写着「-h 可看该子命令全部参数」——两个对不上，人照着 `-h` 找 `--input`
又要翻一轮。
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

# 顶层用法行里那一格：26 条子命令全列一遍。子命令的用法行里不该出现它。
WHOLE_TREE = "{authorize,assets"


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


def first_line(text: str) -> str:
    return text.strip().splitlines()[0] if text.strip() else ""


class UsageScopeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_wrong_flag_prints_that_command_usage(self) -> None:
        done = run(["record", "--event", "x.json"], self.home, self.work)
        self.assertEqual(done.returncode, 2, "参数写错仍退出 2，行为不变")
        self.assertTrue(
            first_line(done.stderr).startswith("用法：intent.py record"),
            f"上面得是 record 的用法行：{first_line(done.stderr)}",
        )
        self.assertNotIn(WHOLE_TREE, done.stderr, "别把 26 条子命令的清单贴上去")
        self.assertIn("--input", done.stderr, "得看得到这条命令收文件的那个参数")
        self.assertIn("intent.py record: 报错", done.stderr, "报错也挂在 record 名下")

    def test_wrong_flag_on_nested_command_shows_nested_usage(self) -> None:
        done = run(["import", "scan", "--watch"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertTrue(
            first_line(done.stderr).startswith("用法：intent.py import scan"),
            f"子命令的子命令也要指到那一层：{first_line(done.stderr)}",
        )
        self.assertNotIn(WHOLE_TREE, done.stderr)
        self.assertIn("--from", done.stderr, "import scan 收路径的是 --from")

    def test_wrong_flag_on_command_without_options(self) -> None:
        done = run(["demo", "--project", "nope"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertTrue(
            first_line(done.stderr).startswith("用法：intent.py demo"),
            first_line(done.stderr),
        )
        self.assertNotIn(WHOLE_TREE, done.stderr)

    def test_unknown_top_level_flag_keeps_whole_tree(self) -> None:
        done = run(["--badflag"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn(
            WHOLE_TREE,
            done.stderr,
            "还没走到哪条子命令时，该列的还是那 26 条，才指得出该挑哪一条",
        )

    def test_wording_still_matches_the_message(self) -> None:
        done = run(["record", "--event", "x.json"], self.home, self.work)
        self.assertIn("不认识的参数：--event", done.stderr, "翻译照旧")
        self.assertIn("-h 可看该子命令全部参数", done.stderr, "承诺照旧")


if __name__ == "__main__":
    unittest.main()
