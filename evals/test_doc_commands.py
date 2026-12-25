"""文档里每一句 `intent <sub> --flag` 都必须是真参数。

外部的人照抄文档，报 `unrecognized arguments: --json` 就是文档在骗人。
`0.7.4` 的 `docs/action.md` 就写过一句 `intent check --json | jq ...`，
而 `check` 从来没有 `--json`（管道里默认就是 JSON）。这条测试把
「文档里的命令」和 argparse 的真参数对齐，改一边忘另一边就会红。

行内反引号与代码块两种写法都扫：代码块是用户真正复制粘贴的地方。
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

DOCS = (
    "README.md",
    "README.zh-CN.md",
    "docs/action.md",
    "docs/quickstart-5min.md",
    "SKILL.md",
    "llms-install.md",
    "CONTRIBUTING.md",
    "testing/README.md",
)

INLINE = re.compile(r"`([^`\n]*intent[^`\n]*)`")
FENCE = re.compile(r"^```[a-zA-Z0-9-]*$")
LINE = re.compile(r"^(?:\$\s+)?intent\s+([a-z][a-z0-9-]*)((?:\s+--[a-z][a-z0-9-]*)*)")
FLAG = re.compile(r"^--[a-z][a-z0-9-]*$")
SUB = re.compile(r"^[a-z][a-z0-9-]*$")


def documented_lines() -> dict[str, list[tuple[str, list[str]]]]:
    """行内反引号里的 `intent ...`，按子命令分组。"""
    found: dict[str, list[tuple[str, list[str]]]] = {}
    for doc in DOCS:
        path = ROOT / doc
        if not path.exists():
            continue
        for match in INLINE.finditer(path.read_text(encoding="utf-8")):
            segment = match.group(1).split("|")[0].strip()
            tokens = segment.split()
            if not tokens or tokens[0] != "intent":
                continue
            rest = [
                token
                for token in tokens[1:]
                if not token.startswith(("'", '"', "<", ".", "~", "$")) and "=" not in token
            ]
            sub: str | None = None
            flags: list[str] = []
            for token in rest:
                if FLAG.match(token):
                    flags.append(token)
                elif sub is None and SUB.match(token):
                    sub = token
            if not sub:
                continue
            found.setdefault(sub, []).append((doc, flags))
    return found


def documented_blocks() -> dict[str, list[tuple[str, list[str]]]]:
    """代码块里以 `intent ` 开头的一行，按子命令分组。"""
    found: dict[str, list[tuple[str, list[str]]]] = {}
    for doc in DOCS:
        path = ROOT / doc
        if not path.exists():
            continue
        inside = False
        for raw in path.read_text(encoding="utf-8").splitlines():
            stripped = raw.strip()
            if FENCE.match(stripped):
                inside = not inside
                continue
            if not inside:
                continue
            match = LINE.match(stripped)
            if not match:
                continue
            sub = match.group(1)
            flags = re.findall(r"--[a-z][a-z0-9-]*", match.group(2) or "")
            found.setdefault(sub, []).append((doc, flags))
    return found


class _HelpCache:
    home = tempfile.mkdtemp()
    work = tempfile.mkdtemp()
    cache: dict[str, tuple[int, str]] = {}

    @classmethod
    def get(cls, sub: str) -> tuple[int, str]:
        if sub not in cls.cache:
            env = dict(os.environ)
            env["INTENT_HOME"] = cls.home
            env["PYTHONUTF8"] = "1"
            done = subprocess.run(
                [sys.executable, "-X", "utf8", str(SCRIPT), sub, "--help"],
                capture_output=True,
                text=True,
                cwd=cls.work,
                env=env,
            )
            cls.cache[sub] = (done.returncode, done.stdout + done.stderr)
        return cls.cache[sub]


class DocCommandsAreRealTest(unittest.TestCase):
    def setUp(self) -> None:
        self.commands = documented_lines()

    def test_docs_mention_commands_at_all(self) -> None:
        self.assertGreaterEqual(len(self.commands), 8, sorted(self.commands))

    def test_every_documented_subcommand_exists(self) -> None:
        for sub in sorted(self.commands):
            code, text = _HelpCache.get(sub)
            self.assertEqual(code, 0, f"{sub}: {text}")

    def test_every_documented_flag_is_accepted(self) -> None:
        for sub, entries in sorted(self.commands.items()):
            _, text = _HelpCache.get(sub)
            for doc, flags in entries:
                for flag in flags:
                    self.assertIn(
                        flag,
                        text,
                        f"{doc} 写了 `intent {sub} {flag}`，但 `intent {sub} --help` 里没有这个参数",
                    )


class DocBlocksAreRealTest(unittest.TestCase):
    def setUp(self) -> None:
        self.commands = documented_blocks()

    def test_code_blocks_mention_commands_at_all(self) -> None:
        self.assertGreaterEqual(len(self.commands), 4, sorted(self.commands))

    def test_every_block_command_exists(self) -> None:
        for sub, entries in sorted(self.commands.items()):
            code, text = _HelpCache.get(sub)
            self.assertEqual(code, 0, f"{sub}: {text}")
            for doc, flags in entries:
                for flag in flags:
                    self.assertIn(
                        flag,
                        text,
                        f"{doc} 的代码块写了 `intent {sub} {flag}`，但 `intent {sub} --help` 里没有这个参数",
                    )
