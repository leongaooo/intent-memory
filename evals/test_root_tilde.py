"""`--root ~/...` 得真的落在家目录，别在当前目录建一个叫 `~` 的文件夹。

0.7.36 真 pip 实测：在建库目录跑 `intent --root "~/.intent-memory" init`，
rc=0、回 `{"revision": 0}`，库却建在 `./~/.intent-memory`；
紧接着不带 `--root` 的 `intent check` 回「库还没建」，因为默认 root 是家目录下的
`.intent-memory`。同一个工具里 `--report "~/rep/x.md"`、`export --output`、
`install-skill` 与 `INTENT_HOME` 都走 expanduser，只有 `--root` 原样传下去。

Windows 上更容易撞：PowerShell 把 `~\\.` 原样交给可执行文件（不像 bash 先展开）。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"


def run(
    args: list[str], home: Path, cwd: Path, intent_home: Path | None = None
) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.pop("INTENT_HOME", None)
    env["HOME"] = str(home)
    env["USERPROFILE"] = str(home)
    env["PYTHONUTF8"] = "1"
    if intent_home is not None:
        env["INTENT_HOME"] = str(intent_home)
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class RootTildeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_tilde_root_lands_in_home(self) -> None:
        done = run(["--root", "~/.intent-memory", "init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.home / ".intent-memory" / "data" / "state.json").is_file())
        self.assertFalse((self.work / "~").exists())

    def test_tilde_root_read_back_from_another_directory(self) -> None:
        run(["--root", "~/.intent-memory", "init"], self.home, self.work)
        other = Path(tempfile.mkdtemp())
        done = run(["--root", "~/.intent-memory", "check"], self.home, other)
        self.assertEqual(done.returncode, 1, done.stderr)
        state = json.loads(done.stdout.strip())
        self.assertTrue(state["ok"], state)
        self.assertFalse((other / "~").exists())

    def test_default_root_still_reads_intent_home(self) -> None:
        store = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work, intent_home=store)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((store / "data" / "state.json").is_file())
        self.assertFalse((self.work / "~").exists())

    def test_relative_root_stays_relative(self) -> None:
        done = run(["--root", "sub/store", "init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue((self.work / "sub" / "store" / "data" / "state.json").is_file())
