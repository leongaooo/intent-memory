"""第一次用的人看得懂报错：别报内部字段名，别把 Windows 路径转义成四个反斜杠。

两处都是 0.7.10 真跑出来的：

- `intent authorize` 不带参数回 `{"error": "Missing non-empty text: authorization.source"}`，
  字段名是内部实现的，人不知道该补哪个 flag。
- 库还没建就跑 `intent import scan` 回 `[Errno 2] No such file or directory:
  'D:\\\\Temp\\\\home\\\\data\\\\state.json'`——路径被 JSON 再转义一遍，读起来像程序坏了。
"""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "intent.py"
sys.path.insert(0, str(SCRIPT.parent))
intent = importlib.import_module("intent")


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


def error_text(done: subprocess.CompletedProcess) -> str:
    return (done.stderr or done.stdout).strip()


class ErrorWordingTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    def test_authorize_without_flags_names_both_flags(self) -> None:
        done = run(["authorize"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = error_text(done)
        self.assertIn("--source", text)
        self.assertIn("--quote", text)
        self.assertNotIn("authorization.source", text)

    def test_import_scan_without_store_says_what_to_run(self) -> None:
        (self.work / "AGENTS.md").write_text("# 一句规则\n", encoding="utf-8")
        done = run(
            ["import", "scan", "--from", "AGENTS.md", "--out", "import.json"],
            self.home,
            self.work,
        )
        self.assertEqual(done.returncode, 1)
        payload = json.loads(error_text(done))
        self.assertIn("intent init", payload["error"])
        self.assertNotIn("Errno", payload["error"])
        self.assertNotIn("\\\\", payload["error"])

    def test_check_and_project_before_init_speak_the_same_chinese(self) -> None:
        """check / project 原来一个说英文、一个直接抛 authorization.json 的 Errno。"""
        for args in (["check"], ["project", "--name", "alpha", "--intent", "用途"]):
            with self.subTest(args=args):
                done = run(args, self.home, self.work)
                self.assertEqual(done.returncode, 1, done.stdout)
                text = error_text(done)
                self.assertIn("intent init", text)
                self.assertNotIn("Store is not initialized", text)
                self.assertNotIn("Errno", text)

    def test_read_commands_before_init_name_the_store_and_the_fix(self) -> None:
        """装完先跑 brief / search / assets / index 是常态，这四个不能只回 Errno 2。"""
        for command in ("brief", "search", "assets", "index"):
            with self.subTest(command=command):
                done = run([command], self.home, self.work)
                self.assertEqual(done.returncode, 1, done.stdout)
                payload = json.loads(error_text(done))
                message = payload["error"]
                self.assertIn("intent init", message)
                self.assertNotIn("Errno", message)
                self.assertNotIn("\\\\", message)


if __name__ == "__main__":
    unittest.main()

class DeletedWorkingDirectoryTest(unittest.TestCase):
    """shell 停在已删目录里：0.7.32 连 `intent --version` 都死在 traceback。

    原来 `hook --cwd` 的默认值在建 parser 时就求值（`default=os.getcwd()`），
    `os.getcwd()` 抛 FileNotFoundError，argparse 还没轮到，整条 CLI 先炸；
    `check` 也拿不到目录，只能一路抛下去。
    """

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())

    @contextlib.contextmanager
    def deleted_directory(self):
        """进一个「建好又删掉」的目录，出来时回到原来的目录。"""
        saved = os.getcwd()
        scratch = Path(tempfile.mkdtemp())
        os.chdir(scratch)
        os.rmdir(scratch)
        try:
            yield
        finally:
            os.chdir(saved)

    def test_version_survives_a_deleted_directory(self) -> None:
        with self.deleted_directory():
            out = io.StringIO()
            saved = sys.argv
            sys.argv = ["intent", "--version"]
            try:
                with self.assertRaises(SystemExit) as caught:
                    with contextlib.redirect_stdout(out):
                        intent.main()
            finally:
                sys.argv = saved
        code = caught.exception.code
        self.assertEqual(code, 0)
        self.assertIn("intent-memory", out.getvalue())
        self.assertNotIn("Traceback", out.getvalue())

    def test_commands_that_need_a_directory_name_the_fix(self) -> None:
        with self.deleted_directory():
            with self.assertRaises(ValueError) as caught:
                intent.directory_or_explain()
        text = str(caught.exception)
        self.assertIn("当前目录已经不存在了", text)
        self.assertIn("先 cd 到一个存在的目录", text)
        self.assertNotIn("Traceback", text)

    def test_check_says_the_directory_is_gone_instead_of_faking_ok(self) -> None:
        run(["init"], self.home, self.work)
        run(["authorize", "--source", "chat", "--quote", "记一下"], self.home, self.work)
        with self.deleted_directory():
            report = intent.integration_report(self.home)
        steps = [row["step"] for row in report["rows"]]
        self.assertEqual(steps, ["库", "项目", "钩子", "技能"])
        project = next(row for row in report["rows"] if row["step"] == "项目")
        self.assertFalse(project["ok"])
        self.assertIn("当前目录已经不存在了", project["detail"])
        self.assertIn("--cwd", project["next"])
        self.assertIn("当前目录不存在", report["verdict"])

