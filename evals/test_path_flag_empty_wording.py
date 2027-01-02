"""第 103 轮：收路径的那几格拿到空值，别把它当成「当前目录」。

第 102 轮只守了 `--input`。同一族还有两格：`import scan --from ""` 被 `Path("")`
变成 `.`，于是回

    没找到能扫的规则文件：. 里只认 CLAUDE.md、AGENTS.md …

人其实什么都没给，读到的却是「这个目录里没有规则文件」——于是会去改一份从来没被
当成路径读过的东西（`zero-hits-must-say-unread-vs-clean` 那条经验说的正是这个坑）。
`import scan --out ""` 同样把「.」当文件名。

改法照第 102 轮那条路：守卫仍在原始 argv 上（`Path("")` 之后空值与 `.` 已经分不开），
只把说法换成「这一格后面是空的 + 该给什么」，异常仍是 `ValueError`、CLI 仍退出 1、
仍回 `{"error": …}`。下面三组对照组守着没变的那些话：

- 不给 `--from`：仍扫当前目录，仍回「没找到能扫的规则文件：<当前目录>」；
- 给一个不存在的 `--from`：仍进 `missing`、仍退出 0；
- `--input` 的两种老说法：第 102 轮的文字逐字不变。
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "intent.py"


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


def payload(done: subprocess.CompletedProcess) -> str:
    return done.stdout + done.stderr


class EmptyPathFlagSaysItIsEmptyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_import_scan_from_empty_string(self) -> None:
        done = run(["import", "scan", "--from", ""], self.home, self.work)
        self.assertEqual(done.returncode, 1, "说法变了，退出码照旧（空值不再当成一次扫描）")
        text = payload(done)
        self.assertIn("--from 后面是空的", text)
        self.assertIn("--from CLAUDE.md", text, "给一条照着能敲的")
        self.assertNotIn('"next"', text, "没扫成，别回一份扫过之后的结论")
        self.assertNotIn('"candidates"', text, "一次扫描都没发生")
        self.assertNotIn("Traceback", text)

    def test_import_scan_from_empty_equals_form(self) -> None:
        done = run(["import", "scan", "--from="], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--from 后面是空的", payload(done))

    def test_import_scan_out_empty_string(self) -> None:
        done = run(["import", "scan", "--out", ""], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = payload(done)
        self.assertIn("--out 后面是空的", text)
        self.assertIn("import-candidates.json", text)

    def test_error_shape_is_still_json(self) -> None:
        done = run(["import", "scan", "--from", ""], self.home, self.work)
        self.assertTrue(payload(done).lstrip().startswith('{"error"'), payload(done))


class OldWordingStillHoldsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp())
        self.work = Path(tempfile.mkdtemp())
        done = run(["init"], self.home, self.work)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_without_from_still_scans_current_directory(self) -> None:
        done = run(["import", "scan"], self.home, self.work)
        self.assertEqual(done.returncode, 0, "不给 --from 仍是一次正常扫描")
        text = payload(done)
        self.assertIn("没找到能扫的规则文件：", text)
        # 比 JSON 里的原值，不比转义后的字面量（Windows 的 `\` 在 JSON 里是 `\\`）
        self.assertIn(str(self.work), json.loads(done.stdout)["next"], "回的是当前目录的绝对路径，不是「.」")
        self.assertNotIn("--from 后面是空的", text)

    def test_missing_from_still_goes_to_missing_list(self) -> None:
        done = run(["import", "scan", "--from", "/nope/x.md"], self.home, self.work)
        self.assertEqual(done.returncode, 0, "给了但不存在：进 missing，不改退出码")
        text = payload(done)
        self.assertIn("missing", text)
        missing = json.loads(done.stdout)["missing"]
        self.assertTrue(
            any(os.path.normcase(Path(item)) == os.path.normcase(Path("/nope/x.md")) for item in missing),
            f"missing 里该是这个路径（按本平台写法）：{missing}",
        )

    def test_stdin_style_input_empty_wording_unchanged(self) -> None:
        done = run(["asset-use", "--input", ""], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        self.assertIn("--input 后面是空的", payload(done))

    def test_input_inline_json_wording_unchanged(self) -> None:
        done = run(["asset-use", "--input", "{}"], self.home, self.work)
        self.assertEqual(done.returncode, 1)
        text = payload(done)
        self.assertIn("--input 要的是文件路径，不是一段 JSON 内容", text)
        self.assertNotIn("找不到这个文件", text)


if __name__ == "__main__":
    unittest.main()
