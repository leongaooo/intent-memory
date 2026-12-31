"""`intent --help` 的清单里，每个子命令都要有一句说明。

实测（0.7.12 / main）：25 个子命令里有 17 个在 `intent --help` 里是空白，只有
`check`/`hook`/`demo` 那几个写过一句；`intent brief --help` 更是只给 usage。
新装的人第一眼看到的就是这份清单，空白就等于「不知道这条是干什么的」。
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"

# 这两个子命令在 argparse 之前就被拦走，各自有自己的 --help。
INTERCEPTED = {"hook", "install-skill"}


def run(args: list[str]) -> str:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    done = subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        env=env,
    )
    return done.stdout + done.stderr


def commands() -> list[str]:
    listing = run(["--help"])
    block = re.search(r"\{([a-z0-9,\-]+)\}", listing)
    assert block, listing
    return sorted(block.group(1).split(","))


def descriptions() -> dict[str, str]:
    found: dict[str, str] = {}
    for line in run(["--help"]).splitlines():
        match = re.match(r"\s{2,}([a-z][a-z0-9\-]*)\s{2,}(\S.*)$", line)
        if match:
            found[match.group(1)] = match.group(2).strip()
    return found


class HelpListsEveryCommandTest(unittest.TestCase):
    def test_every_command_has_a_line_in_the_listing(self) -> None:
        listed = descriptions()
        for name in commands():
            with self.subTest(command=name):
                self.assertIn(name, listed)
                self.assertGreaterEqual(len(listed[name]), 6, listed[name])

    def test_each_command_help_repeats_its_line(self) -> None:
        listed = descriptions()
        for name in commands():
            if name in INTERCEPTED:
                continue
            with self.subTest(command=name):
                shown = run([name, "--help"])
                self.assertIn(listed[name], shown)


class AsciiStdoutTest(unittest.TestCase):
    """终端不是 UTF-8 时（LANG=C、CI 日志、`| head`），帮助不能崩成 traceback。

    0.7.13 实测：`PYTHONIOENCODING=ascii intent --help` 抛 1800 字节的
    UnicodeEncodeError，退出码非 0。用户看到的不是「一条中文帮助」，是「这命令坏了」。
    """

    def run_ascii(self, args: list[str]) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.pop("PYTHONUTF8", None)
        env["PYTHONIOENCODING"] = "ascii"
        env["LANG"] = "C"
        return subprocess.run(
            [sys.executable, "-X", "utf8", str(SCRIPT), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
        )

    def test_help_exits_zero_without_a_traceback(self) -> None:
        done = self.run_ascii(["--help"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("UnicodeEncodeError", done.stderr)
        # 0.7.38 起帮助里的 usage 前缀是「用法：」（argparse 英文壳子已换掉）
        self.assertIn("用法：", done.stdout)

    def test_version_under_ascii_stdout(self) -> None:
        done = self.run_ascii(["--version"])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("intent-memory", done.stdout)


if __name__ == "__main__":
    unittest.main()
