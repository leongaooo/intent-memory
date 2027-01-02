"""帮助页里那句示例，得让人一眼看出是示例，不是规则。

真 CLI 实测（Windows，`intent learn -h` / `intent asset-save -h`）原来是这样：

    --when CONDITIONS     成立条件，可重复：--when 列表页与导出共用同一分页
    --except EXCLUSIONS   例外，可重复：--except 导出一次性全量
    --example [EXAMPLE]   打印一份能过校验的资产模板（…），可指明形态：--example pitfall

三处都是把一句示例直接粘在冒号后面：没有引号、没有「例如」，前面又正好写着
「可重复」，读 `-h` 的人分不清那是**规则**（这两个开关只收这几句）还是**例子**。
asset-save 那处更吃亏：它只给了 pitfall 一个形态，另外两种（module / workflow）
只在敲错时才从报错里看到。

这里钉住：
1. `learn -h` 的两行都标成示例（「例如」），且示例原句还在；
2. `asset-save -h` 列出三种形态，且跟 `ASSET_KINDS` 是同一份；
3. 全部子命令的帮助页里不再有「：--」这种把示例当规则的写法（防新的同类漏回来）；
4. 只动了帮助页：运行面（模板形态、报错、写入、检索）逐项不动。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"
sys.path.insert(0, str(ROOT / "scripts"))
import intent  # noqa: E402


def flat(page: str) -> str:
    """帮助页会被 argparse 按列宽折行；断言整句之前先把折行抹平。"""
    return re.sub(r"\s+", " ", page)


def run(args: list[str], home: Path, cwd: Path):
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    env.pop("INTENT_NO_TIPS", None)
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class HelpMarksExamplesTest(unittest.TestCase):
    def setUp(self) -> None:
        runs = ROOT / "evals/runs"
        runs.mkdir(exist_ok=True)
        self.temporary = tempfile.TemporaryDirectory(prefix="help-example-", dir=runs)
        base = Path(self.temporary.name)
        self.home = base / "lib"
        self.home.mkdir()
        self.work = base / "工作"
        self.work.mkdir()

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def help_of(self, command: str) -> str:
        done = run([command, "-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    def ok(self, args: list[str]) -> dict:
        done = run(args, self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return json.loads(done.stdout)

    # --- learn：两个条件格 -------------------------------------------------

    def test_when_line_is_marked_as_example(self) -> None:
        page = self.help_of("learn")
        self.assertIn("成立条件，可重复；例如 --when 列表页与导出共用同一分页", page)

    def test_except_line_is_marked_as_example(self) -> None:
        page = self.help_of("learn")
        self.assertIn("例外，可重复；例如 --except 导出一次性全量", page)

    def test_learn_no_longer_glues_example_after_colon(self) -> None:
        page = self.help_of("learn")
        self.assertNotIn("可重复：--when", page)
        self.assertNotIn("可重复：--except", page)

    # --- asset-save --example：三种形态都得在帮助页里 ---------------------

    def test_asset_save_help_names_every_kind(self) -> None:
        page = self.help_of("asset-save")
        for kind in intent.ASSET_KINDS:
            self.assertIn(kind, page, f"帮助页里没有 {kind}")

    def test_asset_save_help_says_default_kind(self) -> None:
        page = self.help_of("asset-save")
        self.assertIn("不写就是 module", page)

    def test_asset_save_help_marks_its_example(self) -> None:
        page = self.help_of("asset-save")
        self.assertIn("例如 --example pitfall", page)
        self.assertNotIn("可指明形态：--example", page)

    def test_asset_save_kind_list_matches_the_error_message(self) -> None:
        """帮助页里那三种和真敲错时报的是同一份，不留两套说法。"""
        page = flat(self.help_of("asset-save"))
        done = run(["asset-save", "--example", "nope"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        kinds = " / ".join(intent.ASSET_KINDS)
        self.assertIn(kinds, done.stderr)
        self.assertIn(kinds, page)

    # --- 类级：全部子命令不再有「把示例粘在冒号后」的写法 ------------------

    def test_no_subcommand_glues_example_after_colon(self) -> None:
        top = self.help_of_global()
        names = []
        for line in top.splitlines():
            hit = re.match(r"^\s{2,}([a-z][a-z0-9-]*)\s{2,}\S", line)
            if hit:
                names.append(hit.group(1))
        self.assertGreater(len(names), 20, f"子命令没认全：{names}")
        offenders = []
        for name in names:
            page = self.help_of(name)
            for line in page.splitlines():
                if "：--" in line:
                    offenders.append(f"{name}: {line.strip()}")
        self.assertEqual(offenders, [], "这些帮助行又把示例粘在冒号后面了：\n" + "\n".join(offenders))

    def help_of_global(self) -> str:
        done = run(["-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stdout

    # --- 只动帮助页：运行面逐项不动 ---------------------------------------

    def test_example_default_is_still_module(self) -> None:
        template = self.ok(["asset-save", "--example"])
        self.assertEqual(template["kind"], "module")

    def test_example_pitfall_still_prints_pitfall(self) -> None:
        template = self.ok(["asset-save", "--example", "pitfall"])
        self.assertEqual(template["kind"], "pitfall")

    def test_example_workflow_still_prints_workflow(self) -> None:
        template = self.ok(["asset-save", "--example", "workflow"])
        self.assertEqual(template["kind"], "workflow")

    def test_unknown_example_still_rejected(self) -> None:
        done = run(["asset-save", "--example", "nope"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("资产形态只有", done.stderr)

    def test_two_whens_still_written_and_searchable(self) -> None:
        self.ok(["init"])
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "导出按 500 条分页"])
        self.ok([
            "project", "--id", "demo", "--name", "演示项目",
            "--intent", "验证条件格照旧可写", "--workspace", str(self.work),
        ])
        self.ok([
            "learn", "--statement", "导出按 500 条分页", "--reason", "服务端一次取太多会超时",
            "--when", "列表页与导出共用同一分页", "--when", "单页上限仍是 100",
            "--except", "导出一次性全量", "--quote", "导出按 500 条分页",
        ])
        found = self.ok(["search", "--query", "分页"])
        rule = found["matches"][0]["rule"]
        self.assertEqual(rule["conditions"], ["列表页与导出共用同一分页", "单页上限仍是 100"])
        self.assertEqual(rule["exclusions"], ["导出一次性全量"])

    def test_blank_when_still_rejected(self) -> None:
        self.ok(["init"])
        self.ok(["authorize", "--source", "synthetic-fixture", "--quote", "导出按 500 条分页"])
        done = run(
            [
                "learn", "--statement", "导出按 500 条分页", "--reason", "服务端一次取太多会超时",
                "--when", "   ", "--quote", "导出按 500 条分页",
            ],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        self.assertIn("--when", done.stderr)


if __name__ == "__main__":
    unittest.main()
