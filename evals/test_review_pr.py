"""只读检查器：撞上已定判断的要报出来，不相干的别乱报。"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))

import intent  # noqa: E402


def load():
    spec = importlib.util.spec_from_file_location("review_pr", HERE.parent / "scripts" / "review_pr.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules["review_pr"] = module
    spec.loader.exec_module(module)
    return module


DIFF = """diff --git a/app.py b/app.py
--- a/app.py
+++ b/app.py
@@ -10,3 +10,5 @@ def quote():
     base = load()
+    报价折扣超过 10% 上限也照签，客户催得急
     return base
+    把 README 里的徽章换个位置
"""


class ReviewPrTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = load()

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.home = Path(self.temporary.name) / "store"
        self.home.mkdir(parents=True)
        intent.initialize(self.home)
        intent.set_authorization(self.home, "review-pr-test", "测试环境写入")
        intent.learn(
            self.home,
            {
                "kind": "preference",
                "operation": "upsert",
                "scope": "global",
                "statement": "报价折扣不得超过 10%",
                "reason": "去年有一单打到 15% 被财务退回重签",
                "conditions": ["对外报价"],
                "exclusions": ["客户书面批准的战略客户可按 15%"],
                "source": {"type": "explicit_user", "reference": "2026-11-03 报价", "quote": "折扣不能过 10%。"},
                "status": "active",
            },
            0,
        )

    def tearDown(self):
        self.temporary.cleanup()

    def write_diff(self) -> Path:
        path = Path(self.temporary.name) / "pr.diff"
        path.write_text(DIFF, encoding="utf-8")
        return path

    def test_only_the_related_line_is_reported(self):
        hits = self.mod.collect(
            intent.load_state(self.home), self.mod.added_lines(str(self.write_diff())), "global", None, 0.25
        )
        self.assertEqual(len(hits), 1, hits)
        self.assertEqual(hits[0]["place"], "app.py:11")
        self.assertIn("报价折扣", hits[0]["statement"])

    def test_unrelated_diff_is_quiet(self):
        state = intent.load_state(self.home)
        lines = [{"file": "app.py", "line": 3, "text": "把 README 里的徽章换个位置"}]
        self.assertEqual(self.mod.collect(state, lines, "global", None, 0.25), [])

    def test_paraphrase_slips_through_and_that_is_the_ceiling(self):
        """换个说法就不认了。这条测的是已知上限，不是要它以后能认。"""
        state = intent.load_state(self.home)
        lines = [{"file": "app.py", "line": 3, "text": "报价折扣给到 15%，客户催得急"}]
        self.assertEqual(self.mod.collect(state, lines, "global", None, 0.25), [])

    def test_line_numbers_follow_the_hunk(self):
        lines = self.mod.added_lines(str(self.write_diff()))
        self.assertEqual([line["line"] for line in lines], [11, 13])

    def test_main_renders_and_exits_zero(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            code = self.mod.main(["--diff", str(self.write_diff()), "--state", str(self.home)])
        self.assertEqual(code, 0)
        self.assertIn("app.py:11", buffer.getvalue())

    def test_fail_on_hit_is_opt_in(self):
        with contextlib.redirect_stdout(io.StringIO()):
            code = self.mod.main(
                ["--diff", str(self.write_diff()), "--state", str(self.home), "--fail-on-hit"]
            )
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
