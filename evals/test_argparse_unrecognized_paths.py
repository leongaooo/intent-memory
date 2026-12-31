"""u9：把路径直接甩给命令（没写 --from）时，得说清这条命令收路径的是哪个参数。

`intent import scan CLAUDE.md AGENTS.md` 是最顺手的写法，可它只回
「不认识的参数：…（-h 可看该子命令全部参数）」，人以为文件名写错了，
其实是这条命令只认 `--from`。此前的同类提示只覆盖「用了 --from 还多给一个」。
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


class RawPathsWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.rule = self.work / "a.md"
        self.rule.write_text(
            "# 规则\n"
            "- 订单列表按 50 条分页，导出全量时除外。\n"
            "- 报错文案一律用中文。\n",
            encoding="utf-8",
        )
        self.other = self.work / "b.md"
        self.other.write_text("# 另一份\n- 提交前先跑全量测试。\n", encoding="utf-8")

    def test_two_raw_paths_name_the_flag(self) -> None:
        done = run(
            ["import", "scan", str(self.rule), str(self.other)], self.home, self.work
        )
        self.assertEqual(done.returncode, 2, "写法错仍退出 2，解析行为不变")
        self.assertIn("不认识的参数", done.stderr)
        self.assertIn("收路径的是 --from", done.stderr, "得指名这条命令收路径的参数")
        self.assertIn(str(self.rule), done.stderr, "把它当参数名的那个词点出来")

    def test_single_raw_path_also_names_the_flag(self) -> None:
        done = run(["import", "scan", str(self.rule)], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--from", done.stderr)
        self.assertIn("收路径的是", done.stderr)

    def test_flag_given_keeps_the_repeat_hint_only(self) -> None:
        done = run(
            ["import", "scan", "--from", str(self.rule), str(self.other)],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("一次只收一个值", done.stderr, "这条仍是「重复写」那句")
        self.assertNotIn("收路径的是", done.stderr, "已经指对了参数就别叠加第二句")

    def test_record_points_at_input(self) -> None:
        done = run(["record", str(self.rule)], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("收路径的是 --input", done.stderr)

    def test_output_already_given_stays_quiet(self) -> None:
        done = run(["export", "--output", "out", str(self.rule)], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("收路径的是", done.stderr, "那个收路径的参数已经给了，不该再劝一遍")

    def test_plain_word_stays_quiet(self) -> None:
        done = run(["import", "scan", "锁"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("收路径的是", done.stderr, "普通的词不该被当成路径来解释")

    def test_sentence_function(self) -> None:
        try:
            from argparse_zh import unrecognized_path_sentence
        except ImportError as missing:
            self.fail(f"还没有 unrecognized_path_sentence：{missing}")
        one = unrecognized_path_sentence([r"D:\x\a.md"], "--from")
        self.assertIn(r"D:\x\a.md", one)
        self.assertIn("--from <第一个> --from <第二个>", one)
        two = unrecognized_path_sentence([r"D:\x\a.md", r"D:\x\b.md"], "--from")
        self.assertIn(r"D:\x\a.md", two)
        self.assertIn(r"D:\x\b.md", two, "两个就把两个都点出来，别只说「2 个」")
        many = unrecognized_path_sentence(["a/x.md", "b/y.md", "c/z.md"], "--from")
        self.assertIn("3 个", many, "多了就报数量")


if __name__ == "__main__":
    unittest.main()
