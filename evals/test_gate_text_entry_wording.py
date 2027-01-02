"""`gate` 的 `--text` 那一格：空着要说清，拆不出词要说清。

main 16d8f05 上的两句真话：

    > intent gate --text "   "
    {"error": "--statement 不能是空的：查重要的是那一句判断本身"}          # exit 1

    > intent gate --text "？？"
    {"ok": true, "next_action": "record_new_evidence", "candidates": 0, ...}  # exit 0

第一句是 `validate_query()` 从 `learn` 那边借来的话：gate 没有 `--statement` 这个参数，
人照着改，改的还是上一条命令。第二句更贵：这一句拆不出任何检索词，比对根本没发生，
结论行照样写「不会红：库里没有相近判断」——CI 里这就是一次无声放行，而人读到的是
「问过了，没事」。

这里钉住：`--text` 空着/只有空白 → 点名 `--text` 并说清「没比过 ≠ 不会红」；拆不出词
→ 往 stderr 补一句同样的话（stdout 那份 JSON 一个字不改，脚本还在读它）；完全不给
`--text`、`--demo`、真撞上、正常问没撞上这四族原话一字不改。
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


class GateTextHelperTest(unittest.TestCase):
    """两个 helper 都不碰库，先单独钉住。"""

    def test_empty_and_blank_are_named_as_text_not_statement(self) -> None:
        for value in ("", "   ", "\t\n"):
            note = intent.gate_blank_text_note(value)
            self.assertIn("--text 后面是空的（或者只有空白）", note)
            # gate 里没有 --statement 这一格，说错了人只会拿它去改上一条命令
            self.assertNotIn("--statement", note)
            self.assertIn("没比过", note)
            self.assertIn("intent gate --demo", note)

    def test_missing_text_is_not_blank_text(self) -> None:
        self.assertEqual(intent.gate_blank_text_note(None), "")

    def test_real_text_is_silent(self) -> None:
        self.assertEqual(intent.gate_blank_text_note("订单列表默认每页 50 条"), "")

    def test_punctuation_only_says_nothing_was_compared(self) -> None:
        note = intent.gate_no_terms_note("？？")
        self.assertIn("拆不出能检索的词", note)
        self.assertIn("「？？」", note)
        self.assertIn("不说明库里没有相近判断", note)

    def test_filler_words_only_is_called_out_too(self) -> None:
        self.assertIn("拆不出能检索的词", intent.gate_no_terms_note("a the and"))

    def test_normal_sentences_stay_silent(self) -> None:
        for text in ("订单列表默认每页 50 条", "发布前要跑全量测试", "50"):
            self.assertEqual(intent.gate_no_terms_note(text), "", text)


class GateTextCliTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="gate-text-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()
        self.ok(["init"])
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"])
        self.ok(["project", "--name", "demo", "--intent", "演示", "--expected-revision", "0"])
        self.ok(
            [
                "learn",
                "--statement", "订单列表默认每页 50 条",
                "--reason", "运营按 50 条核对过导出模板",
                "--when", "列表页",
                "--except", "导出一次性全量",
                "--reference", "synthetic-fixture",
                "--quote", "按 50 条",
                "--expected-revision", "1",
            ]
        )

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def ok(self, args: list[str]) -> subprocess.CompletedProcess:
        done = run(args, self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done

    def test_blank_text_is_refused_and_points_at_text(self) -> None:
        done = run(["gate", "--text", "   "], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(done.stdout, "")
        error = json.loads(done.stderr)["error"]
        self.assertIn("--text 后面是空的（或者只有空白）", error)
        self.assertNotIn("--statement", error)

    def test_empty_text_is_refused_the_same_way(self) -> None:
        done = run(["gate", "--text", ""], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--text 后面是空的（或者只有空白）", json.loads(done.stderr)["error"])

    def test_no_text_at_all_keeps_the_old_sentence(self) -> None:
        done = run(["gate"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("gate 要一句要检查的话", json.loads(done.stderr)["error"])

    def test_terms_less_text_keeps_json_and_adds_a_note(self) -> None:
        done = run(["gate", "--text", "？？"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        result = json.loads(done.stdout)
        # 管道里那份 JSON 是给脚本读的：这几个字段一个不能少、一个不能改名
        # （只许多——后来加的 `pending` 就是「多」，缺或改名才算坏）
        for key in (
            "ok", "store", "demo", "project_id", "text",
            "next_action", "candidates", "rows", "top",
        ):
            self.assertIn(key, result)
        self.assertEqual(result["next_action"], "record_new_evidence")
        self.assertEqual(result["candidates"], 0)
        self.assertIn("拆不出能检索的词", done.stderr)
        self.assertIn("没比过", done.stderr)

    def test_real_collision_stays_red_and_silent(self) -> None:
        done = run(["gate", "--text", "订单列表默认每页 50 条"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertEqual(json.loads(done.stdout)["next_action"], "review_existing")
        self.assertEqual(done.stderr, "")

    def test_demo_without_text_does_not_get_the_blank_note(self) -> None:
        done = run(["gate", "--demo"], self.home, self.work)
        self.assertEqual(json.loads(done.stdout)["demo"], True)
        self.assertEqual(done.stderr, "")


if __name__ == "__main__":
    unittest.main()
