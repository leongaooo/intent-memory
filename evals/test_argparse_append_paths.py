"""u8：`--from A B` 这种「一个参数想接两个值」的报错，得说清该重复哪个参数。"""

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


class ScanPathsWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.rule = self.work / "a.md"
        self.rule.write_text(
            "# 规则\n"
            "- 订单列表按 50 条分页，导出全量时除外。\n"
            "- 报错文案一律用中文。\n"
            "- 这个不是判断，只是一句描述。\n",
            encoding="utf-8",
        )
        self.other = self.work / "b.md"

    def test_second_path_names_the_flag_to_repeat(self) -> None:
        done = run(
            ["import", "scan", "--from", str(self.rule), str(self.other)],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 2, "参数写错仍退出 2，行为不变")
        self.assertIn("不认识的参数", done.stderr)
        self.assertIn("--from", done.stderr, "要指名是哪个参数")
        self.assertIn("重复写", done.stderr, "要给出正确写法")
        self.assertIn(str(self.other), done.stderr, "把多出来的那个路径点出来")

    def test_single_path_still_scans(self) -> None:
        done = run(["import", "scan", "--from", str(self.rule)], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        payload = json.loads(done.stdout)
        self.assertEqual(payload["candidates_count"], 1, done.stdout)
        self.assertEqual(payload["missing"], [])

    def test_help_says_how_to_give_several(self) -> None:
        done = run(["import", "scan", "-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        line = next(
            (
                row
                for row in done.stdout.splitlines()
                if row.strip().startswith("--from")
            ),
            "",
        )
        self.assertIn("重复写", line, "帮助里原来一个字都没有，得说清多个怎么写")

    def test_unknown_flag_gets_no_extra_hint(self) -> None:
        done = run(["search", "--idy", "锁"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("--idy", done.stderr)
        self.assertNotIn("重复写", done.stderr, "不是「多给路径」就别多话")

    def test_plain_word_is_not_treated_as_a_path(self) -> None:
        done = run(["import", "scan", "锁"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("重复写", done.stderr, "普通的词不该被当成路径来解释")

    def test_other_append_flag_stays_quiet(self) -> None:
        done = run(
            ["review", "--reference", "x", "--event", "e1", "e2"], self.home, self.work
        )
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("重复写", done.stderr, "`e2` 不像路径，不该冒出「重复写」")

    def test_path_detection_and_sentence(self) -> None:
        try:
            # 在用例里导入：老树上没有这两个函数时，这一条报「缺函数」而不是整份导入失败，
            # 前六条的真实行为差异才看得清楚。
            from argparse_zh import looks_like_path, repeated_flag_sentence
        except ImportError as missing:
            self.fail(f"还没有这两个函数：{missing}")
        self.assertTrue(looks_like_path(str(self.rule)))
        self.assertTrue(looks_like_path(r"D:\x\y"))
        self.assertTrue(looks_like_path("a/b"))
        self.assertFalse(looks_like_path("锁"))
        self.assertFalse(looks_like_path("--idy"))
        one = repeated_flag_sentence([r"D:\x\b.md"], "--from")
        self.assertIn(r"D:\x\b.md", one)
        self.assertIn("--from <第一个> --from <第二个>", one)
        two = repeated_flag_sentence([r"D:\x\b.md", r"D:\x\c.md"], "--from")
        self.assertIn("2 个", two)


if __name__ == "__main__":
    unittest.main()
