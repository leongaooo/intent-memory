"""u13：帮助页里最后两处英文（`--version` 的说明、`--root` 干脆没说明）。

报错文案早就全中文了，可第一次装完敲 `intent -h`，选项区还是这样：

    选项：
      -h, --help            显示这条帮助并退出
      --version             show program's version number and exit
      --root ROOT

两处都不是「中文写得不好」，而是英文原样漏出去、和干脆没写：`--version` 那句是
argparse 自己挂的默认说明（在 `add_argument` 时才加上，`-h` 的中文化在
`__init__` 里，收不到它）；`--root` 没给 `help`，于是只印个 `ROOT`，第一次用的
人看不出这个库建到哪去了。`python <path>/mcp_server.py -h` 的 `--root` 也是一句
英文。

这里只换说明文字：`--version` 仍打印 `intent-memory <版本>`，`--root` 仍按
`INTENT_HOME` → 仓库根 → `~/.intent-memory` 找，解析行为一个字没动。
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
MCP_SCRIPT = ROOT / "scripts" / "mcp_server.py"

sys.path.insert(0, str(ROOT / "scripts"))

from argparse_zh import ChineseArgumentParser  # noqa: E402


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


def run_mcp(args: list[str], home: Path, cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["INTENT_HOME"] = str(home)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(MCP_SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class HelpChineseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_version_line_is_chinese(self) -> None:
        done = run(["-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertNotIn("show program's version number and exit", done.stdout)
        self.assertIn("打印版本号后退出", done.stdout)

    def test_root_line_says_where_the_store_is(self) -> None:
        done = run(["-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        lines = [line for line in done.stdout.splitlines() if line.startswith("  --root")]
        self.assertEqual(len(lines), 1, "选项区该有一行 --root")
        self.assertIn("库的位置", lines[0], "只印个 ROOT 等于没说")
        self.assertIn("INTENT_HOME", lines[0], "得说清环境变量优先")
        self.assertIn("~/.intent-memory", lines[0], "得说清最后落在哪")

    def test_version_flag_still_prints_version(self) -> None:
        done = run(["--version"], self.home, self.work)
        self.assertEqual(done.returncode, 0, "只换说明文字，不该影响 --version")
        text = (done.stdout + done.stderr).strip()
        self.assertTrue(text.startswith("intent-memory "), text)
        self.assertNotIn("show program's", text)

    def test_mcp_server_root_line_is_chinese(self) -> None:
        done = run_mcp(["-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertNotIn("Store containing data/", done.stdout)
        self.assertIn("库的位置", done.stdout)
        self.assertIn("INTENT_HOME", done.stdout)
    def test_mcp_server_description_is_chinese(self) -> None:
        done = run_mcp(["-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertNotIn("MCP server for intent-memory.", done.stdout)
        self.assertNotIn("Exposes the skill over the Model Context Protocol", done.stdout)
        self.assertIn("判断", done.stdout, "-h 头一段得说清这是拿来干什么的")

    def test_mcp_server_help_points_at_mcp_config(self) -> None:
        done = run_mcp(["-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertIn(
            "intent mcp-config",
            done.stdout,
            "第一次接客户端要的是能直接粘的配置，不是让人手抄绝对路径",
        )

    def test_mcp_server_help_says_write_needs_authorization(self) -> None:
        done = run_mcp(["-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertIn("authorization.json", done.stdout, "写入默认是关的，读一遍就该知道")
        self.assertIn("拒", done.stdout)


    def test_subcommand_help_does_not_grow_root_options(self) -> None:
        done = run(["import", "scan", "-h"], self.home, self.work)
        self.assertEqual(done.returncode, 0)
        self.assertNotIn("--version", done.stdout, "子命令没这一格，别硬塞")
        self.assertNotIn("库的位置", done.stdout)
        self.assertIn("--from", done.stdout)
        self.assertNotIn("show program's", done.stdout)

    def test_custom_help_is_not_overwritten(self) -> None:
        parser = ChineseArgumentParser(prog="demo")
        action = parser.add_argument(
            "--version", action="version", version="demo 1.0", help="自己写的说明"
        )
        self.assertEqual(action.help, "自己写的说明")
        plain = ChineseArgumentParser(prog="demo2")
        fallback = plain.add_argument("--version", action="version", version="demo2 1.0")
        self.assertEqual(fallback.help, "打印版本号后退出")


if __name__ == "__main__":
    unittest.main()
