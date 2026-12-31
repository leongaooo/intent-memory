"""u10：把一整句话直接甩给 gate / search / brief 时，得说清该写成 --text / --query。

`intent gate 发布前先跑全量测试`、`intent search 发布` 是最顺手的写法——这三条
命令的本职就是「收一句话」，可它们只回「不认识的参数：…（-h 可看该子命令全部
参数）」，听起来像那个词写错了。u9 只覆盖「词是路径」（`import scan CLAUDE.md`），
句子不是路径，一直没人说。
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


class RawSentenceWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.rule = self.work / "a.md"
        self.rule.write_text("# 规则\n- 报错文案一律用中文。\n", encoding="utf-8")

    def test_gate_raw_sentence_names_text(self) -> None:
        done = run(["gate", "发布前先跑全量测试"], self.home, self.work)
        self.assertEqual(done.returncode, 2, "写法错仍退出 2，解析行为不变")
        self.assertIn("不认识的参数", done.stderr)
        self.assertIn("收一句话的是 --text", done.stderr, "得指名这条命令收句子的是哪个参数")
        self.assertIn("发布前先跑全量测试", done.stderr, "把那句被当成参数名的话点出来")

    def test_search_raw_word_names_query(self) -> None:
        done = run(["search", "发布"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("收一句话的是 --query", done.stderr)
        self.assertIn("发布", done.stderr)

    def test_brief_raw_word_names_query(self) -> None:
        done = run(["brief", "发布"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("收一句话的是 --query", done.stderr)

    def test_flag_given_stays_quiet(self) -> None:
        done = run(["gate", "--text", "只改文案"], self.home, self.work)
        self.assertNotIn("收一句话的是", done.stderr, "参数已经给了，不该再劝一遍")

    def test_raw_path_still_points_at_path_flag(self) -> None:
        done = run(["import", "scan", str(self.rule)], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("收路径的是 --from", done.stderr, "u9 那句还在")
        self.assertNotIn("收一句话的是", done.stderr, "路径与句子是两种错，别叠两句")

    def test_plain_word_on_other_command_stays_quiet(self) -> None:
        done = run(["import", "scan", "锁"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertNotIn("收一句话的是", done.stderr, "没有收句子参数的命令不该被套这句话")

    def test_sentence_function(self) -> None:
        try:
            from argparse_zh import unrecognized_text_sentence
        except ImportError as missing:
            self.fail(f"还没有 unrecognized_text_sentence：{missing}")
        one = unrecognized_text_sentence(["发布前先跑全量测试"], "--text")
        self.assertIn("发布前先跑全量测试", one)
        self.assertIn('--text "', one, "得给一句照抄的写法，带上引号")
        many = unrecognized_text_sentence(["发布前", "先跑", "测试"], "--query")
        self.assertIn("3 个", many, "多了就报数量")


if __name__ == "__main__":
    unittest.main()
