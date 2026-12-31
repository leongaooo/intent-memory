"""u12：只敲 `intent` 时给的是「一张按用途分组的表」，不是一句「用 -h 看」。

#121 已经把「缺必填参数：command」换成「后面要跟一条子命令，起步最常用的三条
是…」，可剩下的 23 条仍只留一句「用 -h 看」。刚装完的人问的是「这工具能干什么」，
把整张表退回去让他自己去翻 `-h`，等于把问题还给他。这里铺的是按用途分好的
六组——搭库、接客户端、写判断、查与门禁、管资产、搬进搬出。

解析行为一个字没动：仍然是缺必填参数、仍然是退出码 2。
"""

from __future__ import annotations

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

from argparse_zh import COMMAND_GROUPS, command_catalog, missing_command_sentence  # noqa: E402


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


def real_subcommands(home: Path, cwd: Path) -> list[str]:
    """从真 `intent -h` 的用法行里取下全部子命令名。"""
    done = run(["-h"], home, cwd)
    assert done.returncode == 0, done.stderr
    match = re.search(r"\{([a-z0-9,\-]+)\}\s*\.\.\.", done.stdout)
    assert match, f"用法行里没找到子命令那一格：\n{done.stdout}"
    return match.group(1).split(",")


class CommandCatalogTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_catalog_covers_every_real_subcommand(self) -> None:
        names = real_subcommands(self.home, self.work)
        catalog = set()
        for _, members in COMMAND_GROUPS:
            catalog.update(members)
        self.assertEqual(
            sorted(catalog - set(names)),
            [],
            "分组表里写了不存在的命令，人照着敲会报错",
        )
        missing = sorted(set(names) - catalog)
        self.assertEqual(missing, [], f"这些命令还没归组，裸 intent 时会掉进「其它」：{missing}")

    def test_bare_root_prints_grouped_map(self) -> None:
        done = run([], self.home, self.work)
        self.assertEqual(done.returncode, 2, "没给子命令仍是写法错，解析行为不变")
        self.assertIn("用法：intent.py", done.stderr, "用法行照旧贴着")
        for label, _ in COMMAND_GROUPS:
            self.assertIn(f"{label}：", done.stderr, "六组都要在，缺一行就少一块地图")
        self.assertNotIn("其它：", done.stderr, "26 条全归好组，不该有漏网的")
        for name in real_subcommands(self.home, self.work):
            self.assertIn(name, done.stderr, f"{name} 没出现在裸命令输出里")

    def test_bare_root_keeps_starter_sentence(self) -> None:
        done = run([], self.home, self.work)
        self.assertIn("起步最常用的三条是：intent init", done.stderr)
        self.assertIn("一共 26 条", done.stderr, "先报总数，人知道这工具多大")

    def test_nested_group_stays_short(self) -> None:
        done = run(["import"], self.home, self.work)
        self.assertEqual(done.returncode, 2)
        self.assertIn("intent import scan", done.stderr)
        self.assertNotIn("搭库：", done.stderr, "三个子命令的小组不用铺表")

    def test_unlisted_name_lands_in_others(self) -> None:
        catalog = command_catalog(["init", "brand-new-thing"])
        self.assertIn("搭库：init", catalog)
        self.assertIn("其它：brand-new-thing", catalog, "没归组的新命令也得列出来，别凭空空掉")

    def test_sentence_function_still_lists_starters(self) -> None:
        text = missing_command_sentence(
            "intent", ["init", "check", "authorize", "export", "gate"]
        )
        self.assertIn("intent init", text)
        self.assertIn("\n  搬进搬出：export", text, "表要另起一行，别挤在一句里")


if __name__ == "__main__":
    unittest.main()
