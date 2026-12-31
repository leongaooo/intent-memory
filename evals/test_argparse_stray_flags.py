"""u9：用错「兄弟命令」的参数时，报错得说清那参数挂在谁名下。

`intent import apply --event 候选.json` 最容易犯：`--event` 是 `apply` 的，
`import apply` 收文件的是 `--input`。argparse 只报「缺必填参数」，那句
`--event` 从头到尾不出现，人看到的像是「我明明给了文件」。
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


class StrayOptionWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.candidates = self.work / "候选.json"
        self.candidates.write_text(
            json.dumps({"candidates": []}, ensure_ascii=False), encoding="utf-8"
        )

    def test_import_apply_with_event_says_where_it_belongs(self) -> None:
        done = run(
            ["import", "apply", "--event", str(self.candidates)], self.home, self.work
        )
        self.assertEqual(done.returncode, 2, "参数写错仍退出 2，行为不变")
        self.assertIn("缺必填参数", done.stderr)
        self.assertIn("--event", done.stderr, "得说出是哪个参数用错了")
        self.assertIn("apply", done.stderr, "得说它属于哪条命令")
        self.assertIn("--input", done.stderr, "得给这条命令收文件的那一个")

    def test_import_apply_missing_only_revision_stays_quiet(self) -> None:
        done = run(
            ["import", "apply", "--input", str(self.candidates)], self.home, self.work
        )
        self.assertEqual(done.returncode, 2)
        self.assertIn("--expected-revision", done.stderr)
        self.assertNotIn("不是这条命令的参数", done.stderr, "没写错参数就不多话")
        self.assertNotIn("--input", done.stderr.split("报错：", 1)[-1], "别把对的参数说成错的")

    def test_wrong_flag_on_command_without_required_args_stays_quiet(self) -> None:
        done = run(["record", "--event", str(self.candidates)], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("不认识的参数", done.stderr)
        self.assertNotIn("不是这条命令的参数", done.stderr, "多做一句反而更乱")

    def test_own_flag_is_never_called_stray(self) -> None:
        done = run(
            ["apply", "--event", "e-1234abcd", "--expected-revision", "0"],
            self.home,
            self.work,
        )
        self.assertNotEqual(done.returncode, 2, "参数齐全就不该是用法错误")
        self.assertNotIn("不是这条命令的参数", done.stdout + done.stderr)

    def test_help_does_not_grow_the_sentence(self) -> None:
        done = run(["import", "apply", "-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertNotIn("不是这条命令的参数", done.stdout)

    def test_sentence_names_one_owner_and_the_file_flag(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        from argparse_zh import stray_option_sentence  # noqa: PLC0415

        text = stray_option_sentence("--event", ["apply"], "--input")
        self.assertIn("--event", text)
        self.assertIn("apply", text)
        self.assertIn("--input", text)
        bare = stray_option_sentence("--event", ["apply"], None)
        self.assertNotIn("收文件", bare, "没确认收文件的参数就别猜")

    def test_required_owner_wins_over_optional_one(self) -> None:
        sys.path.insert(0, str(ROOT / "scripts"))
        from argparse_zh import ChineseArgumentParser  # noqa: PLC0415

        parser = ChineseArgumentParser(prog="intent")
        subs = parser.add_subparsers(dest="command")
        first = subs.add_parser("apply")
        first.add_argument("--event", required=True)
        second = subs.add_parser("review")
        second.add_argument("--event", action="append")
        for child in subs.choices.values():
            child._root = parser
        self.assertEqual(
            subs.choices["apply"]._option_owners()["--event"],
            {"apply": True, "review": False},
        )


if __name__ == "__main__":
    unittest.main()
