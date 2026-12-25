"""文档里每一句 `intent <sub> --flag` 都必须是真参数。

外部的人照抄文档，报 `unrecognized arguments: --json` 就是文档在骗人。
`0.7.4` 的 `docs/action.md` 就写过一句 `intent check --json | jq ...`，
而 `check` 从来没有 `--json`（管道里默认就是 JSON）。这条测试把
「文档里的命令」和 argparse 的真参数对齐，改一边忘另一边就会红。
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
    "SKILL.md",
    "llms-install.md",
    "CONTRIBUTING.md",
)

INLINE = re.compile(r"`([^`\n]*intent[^`\n]*)`")
FLAG = re.compile(r"^--[a-z][a-z0-9-]*$")
SUB = re.compile(r"^[a-z][a-z0-9-]*$")


def documented_commands() -> dict[str, list[tuple[str, list[str]]]]:
    """{subcommand: [(doc, [flags])]}，只认行内反引号里以 `intent ` 开头的片段。"""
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


class DocCommandsAreRealTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.home = tempfile.mkdtemp()
        cls.work = tempfile.mkdtemp()
        cls.commands = documented_commands()
        cls.help: dict[str, tuple[int, str]] = {}

    def help_for(self, sub: str) -> tuple[int, str]:
        if sub not in self.help:
            env = dict(os.environ)
            env["INTENT_HOME"] = self.home
            env["PYTHONUTF8"] = "1"
            done = subprocess.run(
                [sys.executable, "-X", "utf8", str(SCRIPT), sub, "--help"],
                capture_output=True,
                text=True,
                cwd=self.work,
                env=env,
            )
            self.help[sub] = (done.returncode, done.stdout + done.stderr)
        return self.help[sub]

    def test_docs_mention_commands_at_all(self) -> None:
        self.assertGreaterEqual(len(self.commands), 8, sorted(self.commands))

    def test_every_documented_subcommand_exists(self) -> None:
        for sub in sorted(self.commands):
            code, text = self.help_for(sub)
            self.assertEqual(code, 0, f"{sub}: {text}")

    def test_every_documented_flag_is_accepted(self) -> None:
        for sub, entries in sorted(self.commands.items()):
            _, text = self.help_for(sub)
            for doc, flags in entries:
                for flag in flags:
                    self.assertIn(
                        flag,
                        text,
                        f"{doc} 写了 `intent {sub} {flag}`，但 `intent {sub} --help` 里没有这个参数",
                    )
