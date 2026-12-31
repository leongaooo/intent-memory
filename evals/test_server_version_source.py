"""serverInfo 报哪个版本：得跟着手上这份代码走，不能被本机装着的旧包顶掉。"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL_ROOT / "scripts"))


def load_mcp():
    spec = importlib.util.spec_from_file_location(
        "mcp_server", SKILL_ROOT / "scripts/mcp_server.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ServerVersionSourceTest(unittest.TestCase):
    """`server_version()` 该先认手上这份代码自带的 version.json。

    开发机上常见：base 环境里装着 0.6.26 的老 dist，手里的树是 0.7.36。
    先问 importlib.metadata 就会把 0.6.26 报给 MCP 客户端，客户端以为拿到的是旧行为。
    """

    def setUp(self):
        self.mcp = load_mcp()
        self.original = self.mcp.__file__

    def tearDown(self):
        self.mcp.__file__ = self.original

    def test_version_file_next_to_the_module_wins(self):
        """树根有 version.json 时，它说了算——哪怕本机装着另一个版本的 dist。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "version.json").write_text(
                json.dumps({"version": "9.9.9"}, ensure_ascii=False), encoding="utf-8"
            )
            self.mcp.__file__ = str(root / "scripts" / "mcp_server.py")
            self.assertEqual(self.mcp.server_version(), "9.9.9")

    def test_broken_version_file_still_falls_back(self):
        """version.json 坏了不该让 serverInfo 报错，往下找元数据就是了。"""
        try:
            from importlib.metadata import version
            expect = version("intent-memory")
        except Exception:
            self.skipTest("这台机器没装 intent-memory，验不了回退")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "version.json").write_text("{ 这里不是 JSON", encoding="utf-8")
            self.mcp.__file__ = str(root / "scripts" / "mcp_server.py")
            self.assertEqual(self.mcp.server_version(), expect)

    def test_installed_layout_still_asks_the_package(self):
        """包目录里没有 version.json（装好的 wheel 就是这样）时仍走元数据。"""
        try:
            from importlib.metadata import version
            expect = version("intent-memory")
        except Exception:
            self.skipTest("这台机器没装 intent-memory，装好的用户这条验不了")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "intent_memory").mkdir()
            self.mcp.__file__ = str(root / "intent_memory" / "mcp_server.py")
            self.assertEqual(self.mcp.server_version(), expect)


def load_intent():
    spec = importlib.util.spec_from_file_location(
        "intent_cli_version", SKILL_ROOT / "scripts" / "intent.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class CliVersionSourceTest(unittest.TestCase):
    """`intent --version` 与 `serverInfo` 得报同一个版本。

    同一个根因的另一半：MCP 那条先问元数据会报旧 dist，CLI 这条也一样。
    两处口径分叉时，开发机上 `intent --version` 打 0.6.26、serverInfo 打 0.7.36，
    用户没法判断自己跑的到底是哪份代码。
    """

    @classmethod
    def setUpClass(cls):
        cls.intent = load_intent()
        cls.original = cls.intent.__file__

    @classmethod
    def tearDownClass(cls):
        cls.intent.__file__ = cls.original

    def test_own_version_reads_the_tree(self):
        """树根有 version.json 时它说了算——哪怕本机装着另一个版本的 dist。"""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "version.json").write_text(
                json.dumps({"version": "9.9.9", "skill_version": "9.9.9"}),
                encoding="utf-8",
            )
            self.intent.__file__ = str(root / "scripts" / "intent.py")
            self.assertEqual(self.intent.own_version(), "9.9.9")

    def test_own_version_falls_back_without_the_file(self):
        """装好的 wheel 里没有 version.json，这条仍走元数据。"""
        try:
            from importlib.metadata import version
            expect = version("intent-memory")
        except Exception:
            self.skipTest("这台机器没装 intent-memory，验不了回退")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "intent_memory").mkdir()
            self.intent.__file__ = str(root / "intent_memory" / "intent.py")
            self.assertEqual(self.intent.own_version(), expect)

    def test_cli_prints_the_tree_version(self):
        """`--version` 端到端：打出来的号就是树根 version.json 里的号。"""
        expected = json.loads(
            (SKILL_ROOT / "version.json").read_text(encoding="utf-8")
        )["version"]
        result = subprocess.run(
            [sys.executable, "-X", "utf8", str(SKILL_ROOT / "scripts" / "intent.py"),
             "--version"],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        self.assertEqual(result.returncode, 0, result.stderr[-800:])
        self.assertIn(f"intent-memory {expected}", result.stdout)


if __name__ == "__main__":
    unittest.main()
