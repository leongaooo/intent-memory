"""`search` 有词、也确实比过了，但一条都没命中时，屏幕上不能再一声不吭。

真 pip 实测（Windows，库里有 3 条在用判断）：

    > intent search --query "数据库迁移"
    {"revision": 4, "project": null, "matches": []}
    （stderr 一个字没有）

`search` 原来只在「拆不出能检索的词」时说一句；有词但零命中就这么空着交出去，屏幕上
与「库里根本没有判断」「INTENT_HOME 指错了库」「安装坏了」长得一模一样。人最常见
的两个动作是照着更含糊的话再搜一遍，或者以为判断没记上而重记一条。

这里钉住三件事：
1. 库里一条都不含这些词时，说清「比过了、是没人记过」，并给能直接粘的出路；
2. 词只在别的项目里时，说清「不在这个目录的范围里」，别让人以为没记上；
3. stdout 仍是那份 JSON（话只走 stderr），有命中时一个字不加。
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


class SearchZeroHitTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="search-miss-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()
        self.elsewhere = base / "别处"
        self.elsewhere.mkdir()
        self.ok(["init"])
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "按这个来"])
        for statement, quote in (
            ("发布前先跑全量测试", "要发版就先跑全量"),
            ("导出重名时不要覆盖已有文件", "别覆盖，另存一份"),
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

    def ok(self, args: list[str], cwd: Path | None = None) -> dict:
        done = run(args, self.home, cwd or self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    def raw(self, args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess:
        return run(args, self.home, cwd or self.work)

    # --- 该变的：有词、比过了、零命中 -------------------------------

    def test_zero_hit_says_it_was_compared(self) -> None:
        done = self.raw(["search", "--query", "数据库迁移"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["matches"], [])
        self.assertIn("没有一条判断含这些词", done.stderr)
        self.assertIn("数据库迁移", done.stderr)

    def test_zero_hit_offers_paste_ready_way_out(self) -> None:
        done = self.raw(["search", "--query", "数据库迁移"])
        for anchor in ("intent search --query", "intent brief", "intent assets"):
            self.assertIn(anchor, done.stderr, anchor)

    def test_zero_hit_is_not_confused_with_broken_install(self) -> None:
        done = self.raw(["search", "--query", "数据库迁移"])
        self.assertIn("不是装坏了", done.stderr)
        self.assertNotIn("没给要查的问题", done.stderr)

    def test_zero_hit_keeps_stdout_a_plain_json(self) -> None:
        done = self.raw(["search", "--query", "数据库迁移"])
        self.assertEqual(
            sorted(json.loads(done.stdout)), ["matches", "project", "revision"]
        )
        self.assertNotIn("没有一条判断含这些词", done.stdout)

    # --- 该变的：词只在别的项目里 -----------------------------------

    def test_words_live_only_in_another_project(self) -> None:
        self.ok(
            [
                "project", "--id", "demo", "--name", "演示",
                "--intent", "验证范围提示", "--workspace", str(self.work / "demo"),
            ]
        )
        self.ok(
            [
                "learn", "--statement", "星空图配色只用铜金这一支",
                "--reason", "换色会丢品牌识别", "--when", "画星空图时",
                "--except", "客户指定了别的主色", "--quote", "星空图只用铜金",
                "--project", "demo", "--kind", "preference",
            ]
        )
        done = self.raw(["search", "--query", "铜金"], cwd=self.elsewhere)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["matches"], [])
        self.assertIn("不在这个目录的范围里", done.stderr)
        self.assertIn("intent brief --global", done.stderr)
        self.assertNotIn("没人记过这件事", done.stderr)

    def test_same_words_hit_inside_their_own_project(self) -> None:
        (self.work / "demo").mkdir(exist_ok=True)
        self.ok(
            [
                "project", "--id", "demo", "--name", "演示",
                "--intent", "验证范围提示", "--workspace", str(self.work / "demo"),
            ]
        )
        self.ok(
            [
                "learn", "--statement", "星空图配色只用铜金这一支",
                "--reason", "换色会丢品牌识别", "--when", "画星空图时",
                "--except", "客户指定了别的主色", "--quote", "星空图只用铜金",
                "--project", "demo", "--kind", "preference",
            ]
        )
        done = self.raw(["search", "--query", "铜金"], cwd=self.work / "demo")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(len(json.loads(done.stdout)["matches"]), 1)
        self.assertEqual(done.stderr, "")

    # --- 不该变的 -----------------------------------------------

    def test_hit_stays_silent(self) -> None:
        done = self.raw(["search", "--query", "导出"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stderr, "")
        self.assertEqual(
            [m["rule"]["statement"] for m in json.loads(done.stdout)["matches"]],
            ["导出重名时不要覆盖已有文件"],
        )

    def test_no_query_keeps_its_own_line(self) -> None:
        done = self.raw(["search", "--query", ""])
        self.assertIn("没给要查的问题", done.stderr)
        self.assertNotIn("没有一条判断含这些词", done.stderr)

    def test_helper_is_silent_without_words(self) -> None:
        state = intent.load_state(self.home)
        for query in ("", "   ", "？？"):
            self.assertEqual(intent.search_miss_note(state, query, None), "", query)

    def test_helper_returns_strings_not_none(self) -> None:
        state = intent.load_state(self.home)
        for query in ("", "数据库迁移", "导出"):
            self.assertIsInstance(intent.search_miss_note(state, query, None), str)


if __name__ == "__main__":
    unittest.main()
