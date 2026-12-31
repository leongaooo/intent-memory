"""u12：`intent import scan CLAUDE.md` 这种「裸文件名」也该指出 `--from`。

第 119 支已经把「路径直接甩给命令」说成了中文：

    intent import scan docs\\CLAUDE.md
    报错：不认识的参数：docs\\CLAUDE.md（… 看着是个路径；这条命令收路径的是 --from …）

可判断「像不像路径」只认三种：带路径分隔符的、当前目录下真存在的、盘符开头的。
最顺手的那种写法恰恰两个条件都不满足——人在仓库根目录敲 `CLAUDE.md` 当然有
分隔符之外的可能，但一旦当前目录不是仓库根（或者文件名本身打错、大小写不对），
就退回到光秃秃的「不认识的参数：CLAUDE.md」，人以为文件名写错了。

带常见后缀的裸文件名（`.md` / `.json` / `.py` …）和 `import` 认的那几个约定名
（`.cursorrules`）在语义上就是路径，不该依赖「此刻这个文件正好存在」才认。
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


class FileNameHintTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_bare_file_name_points_at_from(self) -> None:
        done = run(["import", "scan", "CLAUDE.md"], self.home, self.work)
        self.assertEqual(done.returncode, 2, "写法错仍是写法错，解析行为不变")
        self.assertIn("不认识的参数：CLAUDE.md", done.stderr)
        self.assertIn("看着是个路径", done.stderr, "裸文件名也得当路径认")
        self.assertIn("--from", done.stderr, "该说清收路径的是哪个参数")

    def test_two_bare_file_names_say_repeat_the_flag(self) -> None:
        done = run(["import", "scan", "CLAUDE.md", "AGENTS.md"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("CLAUDE.md", done.stderr)
        self.assertIn("AGENTS.md", done.stderr)
        self.assertIn("--from", done.stderr)

    def test_bare_file_name_after_flag_says_repeat(self) -> None:
        done = run(
            ["import", "scan", "--from", "CLAUDE.md", "AGENTS.md"], self.home, self.work
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("AGENTS.md 被当成了另一个参数名", done.stderr)
        self.assertIn("一次只收一个值", done.stderr)

    def test_json_file_name_points_at_input(self) -> None:
        done = run(["record", "判断.json"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("看着是个路径", done.stderr)
        self.assertIn("--input", done.stderr, "record 收文件的是 --input")

    def test_plain_word_is_not_a_path(self) -> None:
        done = run(["import", "scan", "notes"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("看着是个路径", done.stderr, "没有后缀的纯词不当路径猜")

    def test_version_string_is_not_a_file_name(self) -> None:
        done = run(["import", "scan", "v0.7.37"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("看着是个路径", done.stderr, "版本号不是文件")

    def test_sentence_flag_still_wins_on_gate(self) -> None:
        done = run(["gate", "README.md"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--text", done.stderr, "gate 不收路径，仍该指 --text")
        self.assertNotIn("看着是个路径", done.stderr, "别把这条命令没有的参数说出来")

    def test_code_file_name_points_at_from(self) -> None:
        # `.go` 以前不在后缀表里，同一个错法只因为后缀不同就退回光秃秃的
        # 「不认识的参数：main.go」，人以为文件名写错了。
        done = run(["import", "scan", "main.go"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("main.go 看着是个路径", done.stderr)
        self.assertIn("--from", done.stderr)

    def test_notebook_file_name_points_at_from(self) -> None:
        done = run(["import", "scan", "分析.ipynb"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("看着是个路径", done.stderr)
        self.assertIn("--from", done.stderr)

    def test_style_sheet_file_name_points_at_from(self) -> None:
        done = run(["import", "scan", "styles.css"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("看着是个路径", done.stderr)


if __name__ == "__main__":
    unittest.main()
