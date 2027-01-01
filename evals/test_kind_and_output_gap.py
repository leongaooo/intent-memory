"""第 95 轮：两处「先说清哪一处写错了」的说法。

一、`intent learn --kind 随便写的种类` 同时又缺 `--when`/`--except` 时，
   报错只讲缺字段，那句「这个 kind 不认识」从头到尾不出现。人把字段补上
   再跑一遍，才被告知种类根本不存在——同一个门槛让人撞两次（与第 94 支
   「必填检查盖掉多余参数」同一族，只是这次被盖住的是写错的枚举值）。
二、`intent export --output ""` 空串被 argparse 转成 `.`，报错就照着印
   「现在给的是 <库目录>」，看上去像人真给了一个目录——其实他什么都没填。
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


FULL = [
    "--statement", "报错要先说清是哪一处",
    "--reason", "人先看的是第一条错，看错了就去改错的地方",
    "--when", "命令行报错",
    "--except", "网络层错误",
    "--quote", "先说清哪里不对",
]


class KindTypoNotMaskedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        allowed = run(
            ["authorize", "--source", "第 95 轮测试", "--quote", "库里得先有授权才能写"],
            self.home, self.work,
        )
        self.assertEqual(allowed.returncode, 0, allowed.stderr)

    def test_typo_kind_with_missing_fields_says_both(self) -> None:
        """kind 写错又缺字段：两件事一次说完，别让 kind 那句被盖掉。"""
        done = run(
            ["learn", "--scope", "global", "--statement", "报错要先说清是哪一处",
             "--reason", "人先看的是第一条错", "--quote", "先说清哪里不对",
             "--kind", "随便写的种类"],
            self.home, self.work,
        )
        self.assertEqual(done.returncode, 1)
        text = done.stdout + done.stderr
        self.assertIn("这个 kind 不认识：「随便写的种类」", text, "写错的种类要点名")
        self.assertIn("--when", text, "缺的字段照旧要列")
        self.assertIn("--except", text)
        self.assertIn("一次说全", text, "两件事要在同一条报错里")

    def test_typo_kind_with_one_missing_field_says_both(self) -> None:
        """只缺 --quote 也一样：kind 那句不能不出现。"""
        done = run(
            ["learn", "--scope", "global", "--statement", "报错要先说清是哪一处",
             "--reason", "人先看的是第一条错", "--when", "命令行报错",
             "--except", "网络层错误", "--kind", "随便写的种类"],
            self.home, self.work,
        )
        self.assertEqual(done.returncode, 1)
        text = done.stdout + done.stderr
        self.assertIn("这个 kind 不认识", text)
        self.assertIn("--quote", text)

    def test_typo_kind_with_empty_store_project_scope_says_all_three(self) -> None:
        """空库 + kind 写错：库里还没项目这件事也别被挤掉。"""
        done = run(
            ["learn", "--scope", "project", "--statement", "报错要先说清是哪一处",
             "--reason", "人先看的是第一条错", "--kind", "随便写的种类"],
            self.home, self.work,
        )
        self.assertEqual(done.returncode, 1)
        text = done.stdout + done.stderr
        self.assertIn("这个 kind 不认识", text)
        self.assertIn("库里还没有项目", text)
        self.assertIn("intent project --name", text)
        self.assertIn("--when", text)

    def test_good_kind_still_reports_only_fields(self) -> None:
        """kind 没错时别扯到 kind 上（原来的口径不变）。"""
        done = run(
            ["learn", "--scope", "global", "--statement", "报错要先说清是哪一处",
             "--reason", "人先看的是第一条错", "--quote", "先说清哪里不对",
             "--kind", "preference"],
            self.home, self.work,
        )
        self.assertEqual(done.returncode, 1)
        text = done.stdout + done.stderr
        self.assertIn("learn 缺这些字段，不代填", text)
        self.assertNotIn("这个 kind 不认识", text)

    def test_no_kind_given_still_defaults_by_scope(self) -> None:
        """不给 --kind 时按 scope 推，不因为新加的检查被拦下。"""
        done = run(["learn", "--scope", "global", *FULL], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class EmptyExportOutputTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_empty_output_says_it_is_empty_not_a_directory(self) -> None:
        """--output "" 要被说成「空的」，不能说成「现在给的是 <库目录>」。"""
        done = run(["export", "--output", ""], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = done.stdout + done.stderr
        self.assertIn("--output 现在是空的", text)
        self.assertIn("exports/intent-memory.zip", text, "给一行能直接抄的")

    def test_output_outside_store_keeps_the_boundary_sentence(self) -> None:
        """库外路径的口径不变（对照，防回归）。"""
        done = run(["export", "--output", str(Path(self.work) / "out.zip")],
                   self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = done.stdout + done.stderr
        self.assertIn("导出包只能写在库里的 exports/ 下", text)
        self.assertNotIn("--output 现在是空的", text)

    def test_output_inside_exports_still_exports(self) -> None:
        """给正常文件名照旧能导出（对照）。"""
        done = run(["export", "--output", "exports/intent-memory.zip"],
                   self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue((self.home / "exports/intent-memory.zip").exists())


if __name__ == "__main__":
    unittest.main()
