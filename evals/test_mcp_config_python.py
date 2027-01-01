"""`mcp-config` / `install-link` 的 `--python` 写歪时，别让人拿着配置去猜。

这一屏的 stdout 是「粘进客户端就能用」的配置块；它里面写着的解释器将来由客户端去 spawn。
写错了不会有任何回报：配置照样打得出来，客户端那边只回一句 spawn … ENOENT 之类的话，
看不出是这里写歪了。所以这一层要自己先说一句（走 stderr，不污染 stdout）。
"""

from __future__ import annotations

import contextlib
import io
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


SKILL_ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("intent", SKILL_ROOT / "scripts/intent.py")
intent = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(intent)


def render(client: str, python, lines: bool = False):
    """跑一次 render_mcp_config，把 stdout / stderr 分开收回来。"""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        text = intent.render_mcp_config(SKILL_ROOT, client, python)
    return text, out.getvalue(), err.getvalue()


def link(client: str, python):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        text = intent.install_link(SKILL_ROOT, client, python)
    return text, out.getvalue(), err.getvalue()


class PathlikeTest(unittest.TestCase):
    def test_separators_drives_and_suffixes_are_paths(self):
        for value in (
            "/usr/bin/python3.12",
            "C:\\Python313\\python.exe",
            "C:python",
            "./venv/bin/python",
            "..\\py.exe",
            "python.exe",
        ):
            self.assertTrue(intent.interpreter_is_pathlike(value), value)

    def test_bare_names_are_not_paths(self):
        for value in ("python", "python3", "python3.12", "py", ""):
            self.assertFalse(intent.interpreter_is_pathlike(value), value)


class NoteTest(unittest.TestCase):
    def test_bare_name_stays_silent(self):
        """名字类靠客户端那边查 PATH，不该被我们插手。"""
        text, out, err = render("cursor", "python3.12")
        self.assertEqual(err, "")
        self.assertEqual(json.loads(text)["mcpServers"]["intent-memory"]["command"], "python3.12")
        self.assertEqual(out, "")

    def test_real_interpreter_stays_silent(self):
        text, _, err = render("cursor", sys.executable)
        self.assertEqual(err, "")
        self.assertEqual(
            json.loads(text)["mcpServers"]["intent-memory"]["command"], sys.executable
        )

    def test_omitted_python_stays_silent(self):
        _, _, err = render("cursor", None)
        self.assertEqual(err, "")

    def test_empty_value_says_which_one_is_used(self):
        """--python "" 不是「没给」：空着会用当前这个，得说出来用的是哪个。"""
        text, _, err = render("cursor", "")
        self.assertIn("后面是空的", err)
        self.assertIn(sys.executable, err)
        self.assertEqual(
            json.loads(text)["mcpServers"]["intent-memory"]["command"], sys.executable
        )

    def test_missing_absolute_path_is_named_with_next_step(self):
        missing = "/no/such/place/python3.13"
        text, _, err = render("cursor", missing)
        self.assertIn(missing, err)
        self.assertIn("找不到", err)
        self.assertIn("which python3", err)
        self.assertIn(sys.executable, err)
        # 配置照旧能粘，但它的 command 就是那个错的路径——所以上面这句必须说。
        self.assertEqual(json.loads(text)["mcpServers"]["intent-memory"]["command"], missing)

    def test_missing_relative_path_is_named_as_given(self):
        text, _, err = render("cursor", "./venv/bin/python")
        self.assertIn("./venv/bin/python", err)
        self.assertIn("找不到", err)

    def test_directory_is_not_an_interpreter(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, _, err = render("cursor", tmp)
        self.assertIn("是个目录", err)

    @unittest.skipIf(os.name == "nt", "Windows 上 os.access(X_OK) 不判可执行位")
    def test_file_without_exec_bit_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            fake = Path(tmp) / "python3.13"
            fake.write_text("#!/bin/sh\n", encoding="utf-8")
            fake.chmod(0o644)
            _, _, err = render("cursor", str(fake))
        self.assertIn("不能直接执行", err)
        self.assertIn(str(fake), err)

    def test_codex_block_also_notes(self):
        text, _, err = render("codex", "/no/such/python")
        self.assertIn("[mcp_servers.intent-memory]", text)
        self.assertIn("找不到", err)

    def test_install_link_notes_but_still_prints_the_link(self):
        text, _, err = link("cursor", "/no/such/python")
        self.assertTrue(text.startswith("cursor://anysphere.cursor-deeplink/mcp/install?"), text)
        self.assertIn("找不到", err)
        self.assertIn("install-link", err)

    def test_note_says_which_tool(self):
        _, _, err = render("cursor", "")
        self.assertIn("mcp-config", err)
        self.assertNotIn("install-link", err)


class CliTest(unittest.TestCase):
    """真敲一遍：stdout 必须还是能被 json.loads 的配置块，话全在 stderr。"""

    def run_cli(self, *args: str):
        env = dict(os.environ, PYTHONPATH=str(SKILL_ROOT / "scripts"), PYTHONIOENCODING="utf-8")
        env["HOME"] = tempfile.mkdtemp(prefix="p111-home-")
        proc = subprocess.run(
            [sys.executable, "-X", "utf8", str(SKILL_ROOT / "scripts" / "intent.py"), *args],
            capture_output=True,
            text=True,
            env=env,
            cwd=str(SKILL_ROOT),
        )
        return proc.returncode, proc.stdout, proc.stderr

    def test_empty_python_exits_zero_with_clean_json(self):
        code, out, err = self.run_cli("mcp-config", "--client", "cursor", "--python", "")
        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(out)["mcpServers"]["intent-memory"]["command"], sys.executable
        )
        self.assertIn("后面是空的", err)

    def test_missing_python_still_prints_config_and_says_why(self):
        code, out, err = self.run_cli(
            "mcp-config", "--client", "cursor", "--python", "/no/such/python3.13"
        )
        self.assertEqual(code, 0, err)
        self.assertEqual(
            json.loads(out)["mcpServers"]["intent-memory"]["command"], "/no/such/python3.13"
        )
        self.assertIn("/no/such/python3.13", err)
        self.assertIn("找不到", err)


if __name__ == "__main__":
    unittest.main()
