"""第 94 轮：两处「参数收到的东西形态不对」的说法。

一、`intent show abc123` / `intent asset-show abc123`——id 直接甩在命令后面，
   而这两条收 id 的是 `--id`。argparse 只报「缺必填参数：--id」，那串 id
   从头到尾不出现，人看到的是「我明明给了 id」。
二、`record --input <目录>`——Windows 上读目录抛的是 PermissionError（WinError 5），
   报错照着异常名说「没有读权限」，人被劝去改权限，其实要做的是换成文件。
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


class StrayValueWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_show_with_raw_id_names_the_flag(self) -> None:
        done = run(["show", "d-1a2b3c"], self.home, self.work)
        self.assertEqual(done.returncode, 2, "写法错仍退出 2，解析行为不变")
        self.assertIn("缺必填参数：--id", done.stderr)
        self.assertIn("d-1a2b3c", done.stderr, "把那串 id 点出来，别让它消失")
        self.assertIn("intent show --id d-1a2b3c", done.stderr, "给一行能直接抄的")

    def test_asset_show_with_raw_id_names_the_flag(self) -> None:
        done = run(["asset-show", "a-77"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("intent asset-show --id a-77", done.stderr)

    def test_other_flag_given_still_hints(self) -> None:
        done = run(["show", "d-1", "--project", "dual-rail"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("intent show --id d-1", done.stderr, "别的参数给了也照样指路")

    def test_option_value_is_not_mistaken_for_stray(self) -> None:
        done = run(["authorize", "--source", "某次对话"], self.home, self.work)
        self.assertEqual(done.returncode, 1, "这条走的是自己的缺字段报错")
        self.assertNotIn("看着像是", done.stderr, "`--source` 的值不是多给的东西")

    def test_plain_command_stays_quiet(self) -> None:
        done = run(["check"], self.home, self.work)
        self.assertNotIn("看着像是", done.stderr)

    def test_sentence_function(self) -> None:
        try:
            from argparse_zh import stray_value_sentence
        except ImportError as missing:
            self.fail(f"还没有 stray_value_sentence：{missing}")
        text = stray_value_sentence("--id", "d-1a2b3c", "intent show")
        self.assertIn("d-1a2b3c", text)
        self.assertIn("intent show --id d-1a2b3c", text)
        self.assertIn("--id", text)


class DirectoryIsNotPermissionTest(unittest.TestCase):
    """目录被说成「没有读权限」：Windows 上就是这么抛的，得按「现在是什么」说。"""

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.folder = self.work / "一个目录"
        self.folder.mkdir()

    def test_record_input_is_a_directory(self) -> None:
        done = run(["record", "--input", str(self.folder)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("这是个目录，不是 JSON 文件", done.stderr)
        self.assertNotIn("没有读权限", done.stderr, "目录不是权限问题")
        self.assertNotIn("Traceback", done.stderr)

    def test_learn_input_is_a_directory(self) -> None:
        done = run(["learn", "--input", str(self.folder)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("这是个目录，不是 JSON 文件", done.stderr)
        self.assertNotIn("没有读权限", done.stderr)

    def test_outcome_input_is_a_directory(self) -> None:
        done = run(["outcome", "--input", str(self.folder)], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("这是个目录，不是 JSON 文件", done.stderr)

    def test_missing_file_keeps_its_own_sentence(self) -> None:
        done = run(["record", "--input", str(self.work / "没有这个.json")], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("找不到这个文件", done.stderr, "文件不在仍是另一句，别混成目录")

    def test_real_directory_still_says_directory(self) -> None:
        done = run(["apply", "--event", str(self.folder), "--expected-revision", "0"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("该填 id，不是文件路径", done.stderr, "`--event` 收 id 的那句没被这次改动带偏")


if __name__ == "__main__":
    unittest.main()
