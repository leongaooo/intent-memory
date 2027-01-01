"""u12：`install-skill --target` 写错位置时的三种样子。

`--target` 是这条命令唯一的"位置"参数，三种写错法各有各的坑：

1. 指到一个**文件**上（`…/intent-memory/SKILL.md`，或者随手给了个 `notes.txt`）：
   `target.iterdir()` 直接抛 `NotADirectoryError`，整条命令崩成 traceback。
2. 指到一个**还不存在**的目录：`--check` / `--dry-run` 只比差异、不建目录，
   可报告里只写「目标 未知」，人以为目录在、只是版本低。
3. 真装到**新目录**：一句不提这目录是刚建出来的，路径少写一个字母也跟着"成功"。

这一组把三处钉住：文件 → 一句中文 + 退出码 2；不存在 → 报告里说「目标还没建，
这次只比差异」；真装 → 说「目标原来不存在，按技能目录新建了它」。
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

sys.path.insert(0, str(ROOT / "scripts"))


def run(args: list[str], cwd: Path) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env["PYTHONUTF8"] = "1"
    return subprocess.run(
        [sys.executable, "-X", "utf8", str(SCRIPT), *args],
        capture_output=True,
        text=True,
        cwd=str(cwd),
        env=env,
    )


class TargetShapeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="target-shape-")
        self.home = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_target_pointing_at_a_file_is_worded_not_a_traceback(self) -> None:
        file_target = self.home / "notes.txt"
        file_target.write_text("x\n", encoding="utf-8")
        result = run(["install-skill", "--target", str(file_target)], self.home)
        out = (result.stdout or "") + (result.stderr or "")
        self.assertEqual(result.returncode, 2, out)
        self.assertIn("--target 要的是一个技能目录，这是个文件", out)
        self.assertIn("给一个目录", out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("NotADirectoryError", out)

    def test_check_on_missing_target_says_it_is_not_built_yet(self) -> None:
        target = self.home / "skills" / "intent-memory"
        result = run(["install-skill", "--check", "--target", str(target)], self.home)
        out = (result.stdout or "") + (result.stderr or "")
        self.assertEqual(result.returncode, 1, out)
        self.assertIn("目标还没建", out)
        self.assertIn("不建目录", out)
        self.assertFalse(target.exists(), "--check 不该把目录建出来")

    def test_dry_run_on_missing_target_does_not_create_it(self) -> None:
        target = self.home / "skills" / "intent-memory"
        result = run(["install-skill", "--dry-run", "--target", str(target)], self.home)
        out = (result.stdout or "") + (result.stderr or "")
        self.assertEqual(result.returncode, 0, out)
        self.assertIn("目标还没建", out)
        self.assertFalse(target.exists(), "--dry-run 不该把目录建出来")

    def test_real_install_says_it_created_the_directory(self) -> None:
        target = self.home / "skills" / "intent-memory"
        result = run(["install-skill", "--target", str(target)], self.home)
        out = (result.stdout or "") + (result.stderr or "")
        self.assertEqual(result.returncode, 0, out)
        self.assertIn("目标原来不存在，按技能目录新建了它", out)
        self.assertTrue((target / "SKILL.md").exists())

    def test_second_install_does_not_claim_it_created_anything(self) -> None:
        target = self.home / "skills" / "intent-memory"
        run(["install-skill", "--target", str(target)], self.home)
        again = run(["install-skill", "--target", str(target)], self.home)
        out = (again.stdout or "") + (again.stderr or "")
        self.assertEqual(again.returncode, 0, out)
        self.assertNotIn("目标原来不存在", out)


if __name__ == "__main__":
    unittest.main()
