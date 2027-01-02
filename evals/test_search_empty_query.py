"""`search` 没拿到能检索的词时，不能把库里的判断铺出来充当「命中」。

真 pip 0.7.37 实测（Windows，库里有 3 条在用判断）：

    > intent search --query ""
    {"revision": 4, "project": null, "matches": [{"score": 0, "rule": {...}}, ...]}
    > intent search
    （同上：按 id 铺前 6 条，score 全是 0，stderr 一个字没有）

`search` 是「按问题找判断」。话里没有词时 `search_state()` 会跳过词过滤，把在用
的判断按 id 原样铺前几条——`brief` 正是靠这个语义铺「本目录该用的判断」。可在
search 这一屏照铺，人会把「前几条」当成「命中」，以为要问的那件事库里真有对应
判断。最容易踩的是 `--query "$VAR"` 而变量没取到值。

这里钉住：没有词时 matches 为空、话说在 stderr；有词时命中一个字不加，0 命中另有一句
（「比过了、库里没有」`search_miss_note`，见 test_search_zero_hit_note.py）；`brief` 的
「全列」语义原样保留。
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
SKILL_ROOT = ROOT
SCRIPT = ROOT / "scripts" / "intent.py"
sys.path.insert(0, str(ROOT / "scripts"))
import intent  # noqa: E402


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


class SearchWithoutQuestionTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="search-noq-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()
        self.ok(["init"])
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"])
        for statement, quote in (
            ("发布前先跑全量测试", "要发版就先跑全量"),
            ("导出重名时不要覆盖已有文件", "别覆盖，另存一份"),
            ("排班表每周五更新", "周五更新排班表"),
        ):
            done = self.ok(
                [
                    "learn", "--statement", statement, "--reason", "记下来的理由",
                    "--when", "相干的时机", "--except", "明确说了例外",
                    "--quote", quote, "--scope", "global", "--kind", "preference",
                ]
            )
            self.assertIn("revision", done, statement)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def ok(self, args: list[str]) -> dict:
        done = run(args, self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def raw(self, args: list[str]) -> subprocess.CompletedProcess:
        return run(args, self.home, self.work)

    # --- 该变的：没有能检索的词 -------------------------------------------

    def test_explicit_empty_query_is_not_served_as_matches(self) -> None:
        done = self.raw(["search", "--query", ""])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["matches"], [])

    def test_missing_query_flag_same_answer(self) -> None:
        done = self.raw(["search"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["matches"], [])

    def test_blank_query_same_answer(self) -> None:
        done = self.raw(["search", "--query", "   "])
        self.assertEqual(json.loads(done.stdout)["matches"], [])

    def test_note_says_this_is_not_a_hit_list(self) -> None:
        done = self.raw(["search"])
        self.assertIn("没给要查的问题", done.stderr)
        self.assertIn("不算命中", done.stderr)
        self.assertIn("intent brief", done.stderr)
        self.assertIn("intent assets", done.stderr)

    def test_note_stays_out_of_stdout(self) -> None:
        done = self.raw(["search", "--query", ""])
        json.loads(done.stdout)  # stdout 仍是一份能解析的 JSON
        self.assertNotIn("没给要查的问题", done.stdout)
        self.assertEqual(
            sorted(json.loads(done.stdout)), ["matches", "project", "revision"]
        )

    def test_punctuation_only_says_no_usable_word(self) -> None:
        done = self.raw(["search", "--query", "？？"])
        self.assertIn("拆不出能检索的词", done.stderr)
        self.assertIn("「？？」", done.stderr)
        self.assertEqual(json.loads(done.stdout)["matches"], [])

    # --- 不该变的：有词 / brief 的全列语义 / assets -------------------------

    def test_query_with_word_keeps_working(self) -> None:
        done = self.raw(["search", "--query", "导出"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, "")
        matches = json.loads(done.stdout)["matches"]
        self.assertEqual(
            [m["rule"]["statement"] for m in matches], ["导出重名时不要覆盖已有文件"]
        )

    def test_query_with_word_but_no_hit_gets_its_own_line(self) -> None:
        done = self.raw(["search", "--query", "数据库迁移"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["matches"], [])
        self.assertNotEqual(done.stderr, "", "0 命中也不是「没给词」，得说一句")
        self.assertNotIn("没给要查的问题", done.stderr, "与「没给词」不是一件事")
        self.assertIn("没有一条判断含这些词", done.stderr)

    def test_brief_still_lists_everything(self) -> None:
        done = self.raw(["brief"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, "")
        self.assertEqual(len(json.loads(done.stdout)["rules"]), 3)

    def test_assets_unchanged(self) -> None:
        done = self.raw(["assets"])
        self.assertEqual(done.returncode, 0, done.stderr)
        json.loads(done.stdout)

    # --- 话本身 -----------------------------------------------------------

    def test_helper_is_silent_when_the_question_has_words(self) -> None:
        self.assertEqual(intent.search_query_note("导出重名"), "")
        self.assertEqual(intent.search_query_note("导出"), "")
        self.assertEqual(intent.search_query_note("数据库迁移"), "")

    def test_helper_separates_blank_from_unusable(self) -> None:
        blank = intent.search_query_note("")
        unusable = intent.search_query_note("？？")
        self.assertNotEqual(blank, unusable)
        self.assertIn("空的", blank)
        self.assertIn("拆不出", unusable)

    def test_helper_returns_strings_not_none(self) -> None:
        for query in ("", "   ", "？？", "a", "导出"):
            self.assertIsInstance(intent.search_query_note(query), str)


if __name__ == "__main__":
    unittest.main()
